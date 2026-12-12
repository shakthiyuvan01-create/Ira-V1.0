# core package
import os as _os

# google-genai 3.x defaults to Gemini API "v1", which has no Live API and
# rejects IRA's microphone stream with HTTP 404. Keep every entry point on v1beta.
_os.environ.setdefault("GOOGLE_GENAI_API_VERSION", "v1beta")
