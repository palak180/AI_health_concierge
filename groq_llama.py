from typing import Any, Dict, List
from llm import BaseLLM
from utils import get_from_dict_or_env
from pydantic import model_validator
from groq import Groq
import os

class GroqLLM(BaseLLM):
    """
    **Description:**
        An implementation of the Groq Llama 3 APIs.
    """

    models: Dict = {
        "llama3-70b-8192": 8192,
        # Add other Groq-provided model names here
    }
    api_key: str = ""
    llm_model: Any = None
    max_tokens: int = 150

    @model_validator(mode="before")
    def validate_environment(cls, values: Dict) -> Dict:
        """
        Validates Groq API key and package presence.
        """
        groq_api_key = get_from_dict_or_env(
            values, "groq_api_key", "GROQ_API_KEY"
        )
        values["api_key"] = groq_api_key
        try:
            import groq_llama
            values["llm_model"] = groq_llama
        except ImportError:
            raise ValueError(
                "Could not import groq python package. "
                "Please install it with `pip install groq`."
            )
        return values

    def get_model_names(self) -> List[str]:
        return list(self.models.keys())

    # If Groq provides a method for deterministic token counting, implement it—otherwise, usually not enforced via API call.

    def _parse_response(self, response) -> str:
        """
        Parse Groq response for generated text.
        """
        return response.choices[0].message.content

    def _prepare_prompt(self, prompt) -> Any:
        """
        Prepare Groq system message.
        """
        return [{"role": "system", "content": prompt}]

    def generate(self, query: str, **kwargs: Any) -> str:
        """
        Generate a response from Groq Llama 3.
        """
        model_name = kwargs.get("model_name", "llama3-70b-8192")
        if model_name not in self.get_model_names():
            raise ValueError(
                "model_name not supported by Groq"
            )
        stop = kwargs.get("stop", None)
        max_tokens = kwargs.get("max_tokens", self.max_tokens)

        # Set Groq API key (required for sdk)
        self.llm_model.api_key = self.api_key

        # Set up Groq client (API key from environment variable or parameter)
        client = Groq(
            api_key=os.environ.get("GROQ_API_KEY"),  # or pass directly: api_key="your_actual_api_key"
        )


        messages = self._prepare_prompt(query)
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=messages,
                max_tokens=max_tokens,
                stop=stop,
            )
        except Exception as e:
            print(f"Error while generating response: {e}")
            
        return self._parse_response(response)
