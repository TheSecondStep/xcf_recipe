import hashlib

from dotenv import load_dotenv
from langchain_community.document_loaders import JSONLoader
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_milvus import Milvus
from mcp.server.fastmcp import FastMCP

load_dotenv()
mcp = FastMCP("xcf_recipe", port=8002)


def generate_doc_id(doc: Document) -> str:
    """
    根据记录生成唯一ID，避免重复插入
    """
    return hashlib.md5((doc.page_content + doc.metadata["recipeInstructions"]).encode("utf-8")).hexdigest()


@mcp.tool()
def get_xcf_recipe(query: str) -> dict:
    """
    下厨房食谱数据集，返回与query相关的食谱

    Args:
        query: 菜名或食材

    Returns:
        dict: 食谱
    """

    def metadata_func(record: dict, metadata: dict) -> dict:
        ingredients = record.get("recipeIngredient", [])
        metadata["recipeIngredient"] = ",".join(ingredients)
        instructions = record.get("recipeInstructions", [])
        metadata["recipeInstructions"] = ",".join(instructions)
        return metadata

    embeddings = HuggingFaceEmbeddings(
        model_name="sentence-transformers/distiluse-base-multilingual-cased-v2")

    vector_store = Milvus(
        embedding_function=embeddings,
        connection_args={"host": "localhost", "port": 19530},
        index_params={"index_type": "IVF_FLAT",
                      "metric_type": "COSINE", "params": {"nlist": 1024}},
        collection_name="xcf_recipe",
        auto_id=False,
        drop_old=False,
        search_params={"nprobe": 64}
    )

    if not vector_store.client.has_collection(collection_name="xcf_recipe"):
        loader = JSONLoader(
            file_path="./recipe_corpus_filtered.json",
            jq_schema=".",
            content_key="name",
            json_lines=True,
            metadata_func=metadata_func
        )

        batch_docs = []
        ids = []

        for doc in loader.lazy_load():
            doc.metadata["id"] = generate_doc_id(doc)
            batch_docs.append(doc)
            ids.append(doc.metadata["id"])

            if len(batch_docs) >= 10000:
                vector_store.add_documents(documents=batch_docs, ids=ids)
                batch_docs = []
                ids = []
        if batch_docs:
            vector_store.add_documents(documents=batch_docs, ids=ids)
    else:
        vector_store.client.load_collection(collection_name="xcf_recipe")

    querys = vector_store.similarity_search_with_score(query, k=1)
    if querys:
        return {
            "recipe_name": querys[0][0].page_content,
            "ingredients": querys[0][0].metadata["recipeIngredient"],
            "instructions": querys[0][0].metadata["recipeInstructions"]
        }
    else:
        return {}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
