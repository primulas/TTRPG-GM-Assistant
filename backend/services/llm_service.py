import json
import re
import requests
from typing import Dict, Any, Optional, Type
from pydantic import BaseModel
from config import settings

class LLMService:
    @staticmethod
    def _extract_json_from_text(text: str) -> Dict[str, Any]:
        """Attempt to extract and parse JSON from raw text, useful for local models."""
        try:
            # Find json block or just parse the text directly
            text = text.strip()
            if text.startswith("```json"):
                text = text[7:]
            if text.endswith("```"):
                text = text[:-3]
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if match:
                text = match.group(0)
            return json.loads(text)
        except Exception as e:
            raise ValueError(f"Failed to parse JSON from LLM output: {e}\nRaw Output: {text}")

    @staticmethod
    def generate_structured(
        prompt: str,
        system_instruction: str,
        response_schema: Type[BaseModel],
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        temperature: float = 0.4
    ) -> Dict[str, Any]:
        """
        Generates structured data using the active LLM provider.
        Truncates the prompt if it exceeds the active provider's token limits.
        """
        backend = settings.LLM_BACKEND
        
        # Simple character-based truncation fallback (approx 4 chars per token)
        if backend == "gemini":
            max_chars = settings.GEMINI_TOKEN_LIMIT * 3
        else:
            max_chars = settings.LOCAL_TOKEN_LIMIT * 3
            
        if len(prompt) > max_chars:
            print(f"Warning: Prompt exceeds approximate token limit for {backend}. Truncating.")
            # Keep the beginning and the end to preserve structure and recent context
            half_allowed = int(max_chars / 2)
            prompt = prompt[:half_allowed] + "\n\n...[TRUNCATED TO FIT CONTEXT WINDOW]...\n\n" + prompt[-half_allowed:]

        if backend == "gemini":
            return LLMService._call_gemini(
                prompt,
                system_instruction,
                response_schema,
                model_name,
                api_key=api_key,
                temperature=temperature
            )
        elif backend == "ollama":
            return LLMService._call_ollama(prompt, system_instruction, response_schema, model_name)
        else:
            raise ValueError(f"Unsupported LLM backend: {backend}")

    @staticmethod
    def _call_gemini(
        prompt: str,
        system_instruction: str,
        response_schema: Type[BaseModel],
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        temperature: float = 0.4
    ) -> Dict[str, Any]:
        from google import genai
        from google.genai import types
        
        active_key = api_key if api_key is not None else settings.GEMINI_API_KEY
        if not active_key:
            raise ValueError("GEMINI_API_KEY is not set in campaign or config.")
            
        from services.model_registry import create_genai_client
        client = create_genai_client(active_key, timeout_ms=60_000, max_attempts=2)
        if model_name:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=temperature,
                ),
            )
        else:
            from services.model_registry import model_registry
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=response_schema,
                temperature=temperature,
            )
            response, _ = model_registry.call_with_model_fallback(
                "text_primary",
                lambda mid: client.models.generate_content(
                    model=mid,
                    contents=prompt,
                    config=config,
                ),
                client=client,
            )

        raw_text = response.text or "{}"
        return json.loads(raw_text)

    @staticmethod
    def _call_ollama(
        prompt: str,
        system_instruction: str,
        response_schema: Type[BaseModel],
        model_name: Optional[str] = None
    ) -> Dict[str, Any]:
        model_id = model_name or settings.DEFAULT_LOCAL_MODEL
        url = f"{settings.OLLAMA_URL}/api/generate"
        
        # Ollama supports format="json", but we must enforce the schema in the prompt
        schema_json = response_schema.schema_json()
        full_prompt = f"{system_instruction}\n\nYou MUST return valid JSON exactly matching this schema:\n{schema_json}\n\nUser Prompt:\n{prompt}"
        
        payload = {
            "model": model_id,
            "prompt": full_prompt,
            "format": "json",
            "stream": False
        }
        
        try:
            response = requests.post(url, json=payload, timeout=120)
            response.raise_for_status()
            data = response.json()
            return LLMService._extract_json_from_text(data.get("response", ""))
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"Ollama API call failed: {e}")

    @staticmethod
    def generate_text(
        prompt: str,
        system_instruction: str,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        temperature: float = 0.7
    ) -> str:
        """Generates raw text using the active LLM provider."""
        backend = settings.LLM_BACKEND
        
        if backend == "gemini":
            from google import genai
            from google.genai import types
            active_key = api_key if api_key is not None else settings.GEMINI_API_KEY
            if not active_key:
                raise ValueError("GEMINI_API_KEY is not set.")
            from services.model_registry import create_genai_client
            client = create_genai_client(active_key, timeout_ms=60_000, max_attempts=2)
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=temperature,
            )
            if model_name:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=config,
                )
            else:
                from services.model_registry import model_registry
                response, _ = model_registry.call_with_model_fallback(
                    "text_primary",
                    lambda mid: client.models.generate_content(
                        model=mid,
                        contents=prompt,
                        config=config,
                    ),
                    client=client,
                )
            return response.text or ""
        elif backend == "ollama":
            model_id = model_name or settings.DEFAULT_LOCAL_MODEL
            url = f"{settings.OLLAMA_URL}/api/generate"
            payload = {
                "model": model_id,
                "prompt": f"{system_instruction}\n\n{prompt}",
                "stream": False
            }
            response = requests.post(url, json=payload, timeout=120)
            response.raise_for_status()
            return response.json().get("response", "")
        else:
            raise ValueError(f"Unsupported LLM backend for text generation: {backend}")
