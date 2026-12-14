"""Hermes PluginManager entrypoint for MSW synthetic audio pilot."""
import json
from .voice import status, transcribe_synthetic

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
