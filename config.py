import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment configuration:
# 1. Local .env in module directory
# 2. agentic.env in workspace directory
# 3. Standard environment fallback
_current_dir = Path(__file__).resolve().parent
load_dotenv(_current_dir / ".env")
load_dotenv(_current_dir.parent / "agentic.env")
load_dotenv(r"C:\projects\agentic\agentic.env")
load_dotenv()

LLM_MODE = os.getenv("LLM_MODE", "bedrock")  # Changed default to bedrock
DATABASE_URL = os.getenv("DATABASE_URL")
VECTOR_DB_URL = os.getenv("VECTOR_DB_URL")
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
BEDROCK_API_KEY = os.getenv("BEDROCK_API_KEY")

def get_llm(temperature=0.3):
    """
    Get LLM instance based on LLM_MODE.
    
    Modes:
        - "bedrock" (default): AWS Bedrock with Claude 3.5 Sonnet
        - "groq": Groq with Llama 3.3 70B (legacy dev mode)
    
    Environment variables:
        - BEDROCK_API_KEY: Required for bedrock mode
        - GROQ_API_KEY: Required for groq mode (legacy)
        - AWS_REGION: AWS region for Bedrock (default: us-east-1)
    """
    if LLM_MODE == "groq":
        # Legacy Groq mode for development
        from langchain_groq import ChatGroq
        apikey = os.getenv("GROQ_API_KEY")
        if not apikey:
            raise ValueError("GROQ_API_KEY not found in environment")
        llm = ChatGroq(
            model="llama-3.3-70b-versatile",
            groq_api_key=apikey,
            temperature=0.7,
        )
        return llm
    else:
        # Bedrock mode (default)
        import boto3
        from langchain_aws import ChatBedrock
        
        if not BEDROCK_API_KEY:
            raise ValueError("BEDROCK_API_KEY not found in environment")
        
        # Create Bedrock client with credentials
        client = boto3.client(
            "bedrock-runtime",
            region_name="us-east-1",
            aws_access_key_id=AWS_ACCESS_KEY_ID,
            aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
        )
        
        return ChatBedrock(
            client=client,
            model_id = "ap.anthropic.claude-3-5-sonnet-20241022-v2:0",
            provider="anthropic",   # ← ADD THIS LINE

            model_kwargs={
                "max_tokens": 4096,
                "temperature": temperature,
                "top_p": 0.9,
            }
        )

if __name__ == "__main__":
    llm = get_llm()
    print("LLM initialized successfully:", type(llm))
