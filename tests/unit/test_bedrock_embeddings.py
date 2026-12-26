"""Bedrock provider against a stubbed AWS client (no network or credentials)."""

import io
import json

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from backend.providers.embeddings.service import BedrockEmbeddingProvider


def _reply(vector: list[float]) -> dict:
    raw = json.dumps({"embedding": vector}).encode()
    return {"body": StreamingBody(io.BytesIO(raw), len(raw)), "contentType": "application/json"}


def _provider(dimension: int = 4):
    client = boto3.client(
        "bedrock-runtime", region_name="ap-south-1", aws_access_key_id="x", aws_secret_access_key="y"
    )
    provider = BedrockEmbeddingProvider(
        model_name="amazon.titan-embed-text-v2:0", region="ap-south-1", dimension=dimension, client=client
    )
    return provider, Stubber(client)


@pytest.mark.asyncio
async def test_sends_titan_request_and_reads_the_vector():
    provider, stub = _provider()
    body = json.dumps({"inputText": "hello", "dimensions": 4, "normalize": True})
    stub.add_response(
        "invoke_model", _reply([0.5, 0.5, 0.5, 0.5]),
        {"modelId": "amazon.titan-embed-text-v2:0", "body": body},
    )
    with stub:
        assert await provider.embed_texts(["hello"]) == [[0.5, 0.5, 0.5, 0.5]]


@pytest.mark.asyncio
async def test_rejects_a_vector_of_the_wrong_size():
    provider, stub = _provider()
    stub.add_response("invoke_model", _reply([1.0, 0.0]), {"modelId": ANY, "body": ANY})
    with stub, pytest.raises(ValueError, match="dimensions"):
        await provider.embed_query("hello")
