import json
import boto3

client = boto3.client("bedrock-runtime", region_name="ap-southeast-2")

response = client.invoke_model(
    modelId="au.anthropic.claude-sonnet-4-5-20250929-v1:0",
    body=json.dumps({
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 512,
        "messages": [{"role": "user", "content": "In one sentence, what is Amazon Bedrock?"}],
    }),
)

data = json.loads(response["body"].read())
print(data["content"][0]["text"])