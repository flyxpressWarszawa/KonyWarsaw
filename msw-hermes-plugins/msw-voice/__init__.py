"""Hermes PluginManager entrypoint for MSW synthetic audio pilot."""
import json
from .voice import status, transcribe_synthetic, issue_upload_link, fetch_upload_result

def register(ctx):
    schema_health = {
        "name": "msw_voice_health",
        "description": "Check the MSW free Whisper voice pilot; no audio or secrets are sent.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    }
    def handle_health(params, **kwargs):
        return json.dumps(status(), ensure_ascii=False)

    schema_transcribe = {
        "name": "msw_voice_transcribe_synthetic",
        "description": "Pilot only: transcribe an approved synthetic Polish WAV file from the isolated voice-test directory. Never use customer audio.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Synthetic basename e.g. synthetic-01.wav; never a path or URL"},
            },
            "required": ["filename"],
            "additionalProperties": False,
        },
    }
    def handle_transcribe(params, **kwargs):
        return json.dumps(transcribe_synthetic(params.get("filename")), ensure_ascii=False)
    ctx.register_tool(name="msw_voice_health", toolset="msw_voice", schema=schema_health,
                      handler=handle_health)
    ctx.register_tool(name="msw_voice_transcribe_synthetic", toolset="msw_voice",
                      schema=schema_transcribe, handler=handle_transcribe)

    schema_issue = {
        "name": "msw_voice_issue_upload_link",
        "description": "Create a single-use HTTPS customer voice upload link (10 min) with required explicit consent on a form. No audio or personal data in prompts. Do not send automatically to any contacts.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    }
    def handle_issue(params, **kwargs):
        return json.dumps(issue_upload_link(), ensure_ascii=False)

    schema_fetch = {
        "name": "msw_voice_fetch_result",
        "description": "Receive exactly once a consented, already transcribed voice ticket from the MSW private audio service. Human verification is required before action. The transcript is deleted on read.",
        "parameters": {
            "type": "object",
            "properties": {
                "ticket": {"type": "string", "description": "Exactly 32 lowercase hexadecimal characters given on the customer upload confirmation."},
            },
            "required": ["ticket"],
            "additionalProperties": False,
        },
    }
    def handle_fetch(params, **kwargs):
        return json.dumps(fetch_upload_result(params.get("ticket")), ensure_ascii=False)
    ctx.register_tool(name="msw_voice_issue_upload_link", toolset="msw_voice", schema=schema_issue,
                      handler=handle_issue)
    ctx.register_tool(name="msw_voice_fetch_result", toolset="msw_voice", schema=schema_fetch,
                      handler=handle_fetch)
