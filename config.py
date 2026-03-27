import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq
load_dotenv(r"C:\projects\agentic\agentic.env")

LLM_MODE = os.getenv("LLM_MODE", "dev")
DATABASE_URL = os.getenv("DATABASE_URL")
VECTOR_DB_URL = os.getenv("VECTOR_DB_URL")
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")

def get_llm(temperature=0.3):
    if LLM_MODE == "dev":
        apikey=os.getenv("GROQ_API_KEY")
        llm = ChatGroq(
            model="llama-3.3-70b-versatile",
            groq_api_key=apikey,
            temperature=0.7,
        )
        return llm
    else:
        import boto3
        from langchain_aws import ChatBedrock
        client = boto3.client("bedrock-runtime", region_name=AWS_REGION)
        return ChatBedrock(
            client=client,
            model_id="amazon.titan-text-premier-v1:0",
            model_kwargs={"maxTokenCount": 2048, "temperature": temperature}
        )

get_llm()
