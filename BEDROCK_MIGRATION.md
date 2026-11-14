# Bedrock Migration Guide

## Overview

The SAR Generator has been updated to use AWS Bedrock as the default LLM provider, replacing Groq. This provides better enterprise integration, improved reliability, and access to Claude 3.5 Sonnet.

## What Changed

### Default LLM Provider
- **Before**: Groq with Llama 3.3 70B (dev mode)
- **After**: AWS Bedrock with Claude 3.5 Sonnet (default)

### Configuration Changes

#### New Environment Variables
```bash
LLM_MODE=bedrock                    # Set to "bedrock" (default) or "groq" (legacy)
BEDROCK_API_KEY=<your_key>          # Required for Bedrock mode
```

#### Updated config.py
- Default `LLM_MODE` changed from `"dev"` to `"bedrock"`
- Added `BEDROCK_API_KEY` environment variable
- Improved error handling for missing API keys
- Updated Bedrock model to Claude 3.5 Sonnet
- Increased max_tokens from 2048 to 4096

### Model Specifications

#### Bedrock (Default)
```python
Model: anthropic.claude-3-5-sonnet-20241022-v2:0
Max Tokens: 4096
Temperature: 0.3 (configurable)
Top P: 0.9
```

#### Groq (Legacy)
```python
Model: llama-3.3-70b-versatile
Temperature: 0.7
```

## Migration Steps

### 1. Update Environment File

Add to your `.env` or `agentic.env`:

```bash
# Set LLM mode to bedrock
LLM_MODE=bedrock

# Add your Bedrock API key
BEDROCK_API_KEY=your_bedrock_api_key_here

# Ensure AWS credentials are set
AWS_ACCESS_KEY_ID=your_aws_access_key
AWS_SECRET_ACCESS_KEY=your_aws_secret_key
AWS_REGION=us-east-1
```

### 2. Verify AWS Credentials

Ensure your AWS credentials have permissions for:
- `bedrock-runtime:InvokeModel`
- `bedrock-runtime:InvokeModelWithResponseStream`

### 3. Test Configuration

Run a quick test:

```python
from config import get_llm

# This should now return a Bedrock ChatBedrock instance
llm = get_llm()
print(f"LLM Type: {type(llm)}")
print(f"Model: {llm.model_id}")
```

Expected output:
```
LLM Type: <class 'langchain_aws.chat_models.bedrock.ChatBedrock'>
Model: anthropic.claude-3-5-sonnet-20241022-v2:0
```

### 4. Run Pipeline Test

Test the full pipeline:

```bash
python testing/pipeline.py
```

## Rollback to Groq (If Needed)

If you need to temporarily use Groq:

1. Set `LLM_MODE=groq` in your `.env`
2. Ensure `GROQ_API_KEY` is set
3. Restart your application

```bash
# In .env
LLM_MODE=groq
GROQ_API_KEY=your_groq_api_key
```

## Benefits of Bedrock

### Enterprise Features
- Better compliance and data governance
- VPC endpoint support for private networking
- AWS CloudWatch integration for monitoring
- IAM-based access control

### Performance
- Lower latency for AWS-hosted applications
- Better rate limits for production workloads
- Consistent availability SLA

### Cost
- Pay-per-use pricing with no subscription
- Volume discounts available
- Better cost predictability

## Troubleshooting

### Error: "BEDROCK_API_KEY not found in environment"

**Solution**: Add `BEDROCK_API_KEY` to your `.env` file

```bash
BEDROCK_API_KEY=your_key_here
```

### Error: "Could not connect to the endpoint URL"

**Solution**: Check your AWS region and credentials

```bash
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=your_key
AWS_SECRET_ACCESS_KEY=your_secret
```

### Error: "AccessDeniedException"

**Solution**: Ensure your IAM user/role has Bedrock permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream"
      ],
      "Resource": "arn:aws:bedrock:*:*:model/anthropic.claude-3-5-sonnet-20241022-v2:0"
    }
  ]
}
```

### Error: "Model not found"

**Solution**: Ensure Claude 3.5 Sonnet is enabled in your AWS account:

1. Go to AWS Bedrock console
2. Navigate to "Model access"
3. Request access to "Anthropic Claude 3.5 Sonnet"
4. Wait for approval (usually instant)

## Performance Comparison

| Metric | Groq (Llama 3.3 70B) | Bedrock (Claude 3.5 Sonnet) |
|--------|----------------------|------------------------------|
| Latency | ~2-3s | ~3-5s |
| Quality | Good | Excellent |
| Context Window | 8K tokens | 200K tokens |
| Cost per 1M tokens | ~$0.50 | ~$3.00 (input) / $15.00 (output) |
| Rate Limits | 30 req/min | 100 req/min (default) |
| Compliance | Limited | Enterprise-grade |

## Support

For issues or questions:
1. Check the troubleshooting section above
2. Review AWS Bedrock documentation
3. Check application logs for detailed error messages
4. Contact your AWS support team for Bedrock-specific issues

## References

- [AWS Bedrock Documentation](https://docs.aws.amazon.com/bedrock/)
- [Claude 3.5 Sonnet Model Card](https://www.anthropic.com/claude)
- [LangChain AWS Integration](https://python.langchain.com/docs/integrations/chat/bedrock)
