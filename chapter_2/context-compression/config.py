"""
Configuration module for Context Compression Experiment
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load the shared repository credentials first, then allow an experiment-local
# .env to override them.  This mirrors the Azure setup used by the other
# chapter experiments without copying credentials into this directory.
_EXPERIMENT_DIR = Path(__file__).resolve().parent
load_dotenv(_EXPERIMENT_DIR.parent.parent / ".env")
load_dotenv(_EXPERIMENT_DIR / ".env", override=True)


class Config:
    """Configuration settings for the context compression experiment"""
    
    # API Configuration
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "azure").lower()
    LLM_PROVIDER = {"qwen": "dashscope", "bailian": "dashscope"}.get(
        LLM_PROVIDER, LLM_PROVIDER
    )
    DASHSCOPE_API_KEY: str = os.getenv("DASHSCOPE_API_KEY", "")
    DASHSCOPE_BASE_URL: str = os.getenv(
        "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    MOONSHOT_API_KEY: str = os.getenv("MOONSHOT_API_KEY", "")
    MOONSHOT_BASE_URL: str = "https://api.moonshot.cn/v1"

    # Azure OpenAI configuration.  MODEL_NAME is the Azure *deployment name*,
    # while AZURE_OPENAI_CHAT_MODEL is only retained as descriptive metadata.
    AZURE_OPENAI_CHAT_KEY: str = os.getenv("AZURE_OPENAI_CHAT_KEY", "")
    AZURE_OPENAI_CHAT_ENDPOINT: str = os.getenv("AZURE_OPENAI_CHAT_ENDPOINT", "")
    AZURE_OPENAI_CHAT_DEPLOYMENT_NAME: str = os.getenv(
        "AZURE_OPENAI_CHAT_DEPLOYMENT_NAME", ""
    )
    AZURE_OPENAI_CHAT_MODEL: str = os.getenv("AZURE_OPENAI_CHAT_MODEL", "")
    AZURE_API_VERSION: str = os.getenv("AZURE_API_VERSION", "2024-08-01-preview")

    # Universal fallback: 当 MOONSHOT_API_KEY 缺失但设置了 OPENROUTER_API_KEY 时，
    # 自动改走 OpenRouter（kimi-* 模型名映射为 moonshotai/kimi-k2）。
    OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
    
    SERPER_API_KEY: str = os.getenv("SERPER_API_KEY", "")
    SERPER_BASE_URL: str = "https://google.serper.dev"
    
    # Model Configuration
    MODEL_NAME: str = os.getenv(
        "MODEL_NAME",
        AZURE_OPENAI_CHAT_DEPLOYMENT_NAME if LLM_PROVIDER == "azure"
        else "qwen3.7-plus" if LLM_PROVIDER == "dashscope" else "kimi-k3",
    )
    MODEL_TEMPERATURE: float = float(os.getenv("MODEL_TEMPERATURE", "0.3"))
    MODEL_MAX_TOKENS: int = int(os.getenv("MODEL_MAX_TOKENS", "8192"))
    
    # Agent Configuration
    MAX_ITERATIONS: int = int(os.getenv("MAX_ITERATIONS", "50"))
    ENABLE_VERBOSE: bool = os.getenv("ENABLE_VERBOSE", "false").lower() == "true"
    
    # Compression Configuration
    MAX_WEBPAGE_LENGTH: int = int(os.getenv("MAX_WEBPAGE_LENGTH", "50000"))
    SUMMARY_MAX_TOKENS: int = int(os.getenv("SUMMARY_MAX_TOKENS", "500"))
    
    # Context Window Configuration
    CONTEXT_WINDOW_SIZE: int = 128000  # 128K context budget for the compression demo (K3 supports up to 1M)
    
    # Logging Configuration
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FORMAT: str = "%(asctime)s - %(levelname)s - %(name)s - %(message)s"
    
    # File paths
    RESULTS_DIR: str = "results"
    CACHE_DIR: str = "cache"
    
    @classmethod
    def validate(cls) -> bool:
        """
        Validate required configuration
        
        Returns:
            True if configuration is valid
        """
        try:
            api_key, endpoint, model = cls.resolve_llm()
        except ValueError as exc:
            print(f"ERROR: {exc}")
            return False

        if cls.LLM_PROVIDER == "azure":
            missing = []
            if not api_key:
                missing.append("AZURE_OPENAI_CHAT_KEY")
            if not endpoint:
                missing.append("AZURE_OPENAI_CHAT_ENDPOINT")
            if not model:
                missing.append("AZURE_OPENAI_CHAT_DEPLOYMENT_NAME (or MODEL_NAME)")
            if missing:
                print("ERROR: Missing Azure OpenAI configuration: " + ", ".join(missing))
                return False
        elif not api_key:
            print(f"ERROR: API key is not set for provider {cls.LLM_PROVIDER}")
            return False
        
        if not cls.SERPER_API_KEY:
            print("WARNING: SERPER_API_KEY is not set")
            print("Web search functionality will be limited")
            print("Get a free API key at: https://serper.dev")
        
        return True
    
    @classmethod
    def resolve_llm(cls):
        """Return ``(api_key, endpoint, deployment_or_model)``.

        Azure uses its resource endpoint and deployment name.  The remaining
        branches preserve the experiment's previous compatible OpenAI clients
        for an explicit provider override.
        """
        if cls.LLM_PROVIDER == "azure":
            return (
                cls.AZURE_OPENAI_CHAT_KEY,
                cls.AZURE_OPENAI_CHAT_ENDPOINT,
                cls.MODEL_NAME or cls.AZURE_OPENAI_CHAT_DEPLOYMENT_NAME,
            )
        if cls.LLM_PROVIDER == "dashscope":
            return cls.DASHSCOPE_API_KEY, cls.DASHSCOPE_BASE_URL, cls.MODEL_NAME
        if cls.LLM_PROVIDER in {"kimi", "moonshot"}:
            return cls.MOONSHOT_API_KEY, cls.MOONSHOT_BASE_URL, cls.MODEL_NAME
        if cls.LLM_PROVIDER == "openrouter":
            return cls.OPENROUTER_API_KEY, "https://openrouter.ai/api/v1", cls.MODEL_NAME
        raise ValueError(f"Unsupported LLM_PROVIDER: {cls.LLM_PROVIDER}")

    @classmethod
    def create_llm_client(cls):
        """Create the SDK client appropriate for ``LLM_PROVIDER``."""
        api_key, endpoint, _ = cls.resolve_llm()
        if cls.LLM_PROVIDER == "azure":
            from openai import AzureOpenAI

            return AzureOpenAI(
                api_key=api_key,
                azure_endpoint=endpoint,
                api_version=cls.AZURE_API_VERSION,
            )

        from openai import OpenAI

        return OpenAI(api_key=api_key, base_url=endpoint)

    @classmethod
    def create_directories(cls):
        """Create necessary directories if they don't exist"""
        os.makedirs(cls.RESULTS_DIR, exist_ok=True)
        os.makedirs(cls.CACHE_DIR, exist_ok=True)
    
    @classmethod
    def print_config(cls):
        """Print current configuration (hiding sensitive data)"""
        print("\n" + "="*50)
        print("CONFIGURATION")
        print("="*50)
        print(f"Model: {cls.MODEL_NAME}")
        print(f"Temperature: {cls.MODEL_TEMPERATURE}")
        print(f"Max Tokens: {cls.MODEL_MAX_TOKENS}")
        print(f"Max Iterations: {cls.MAX_ITERATIONS}")
        print(f"Context Window: {cls.CONTEXT_WINDOW_SIZE:,} tokens")
        print(f"Max Webpage Length: {cls.MAX_WEBPAGE_LENGTH:,} chars")
        print(f"Summary Max Tokens: {cls.SUMMARY_MAX_TOKENS}")
        print(f"Provider: {cls.LLM_PROVIDER}")
        print(f"Azure OpenAI Endpoint Set: {'Yes' if cls.AZURE_OPENAI_CHAT_ENDPOINT else 'No'}")
        print(f"Azure OpenAI Deployment Set: {'Yes' if cls.AZURE_OPENAI_CHAT_DEPLOYMENT_NAME else 'No'}")
        print(f"Azure OpenAI API Key Set: {'Yes' if cls.AZURE_OPENAI_CHAT_KEY else 'No'}")
        print(f"DashScope API Key Set: {'Yes' if cls.DASHSCOPE_API_KEY else 'No'}")
        print(f"Kimi API Key Set: {'Yes' if cls.MOONSHOT_API_KEY else 'No'}")
        print(f"Serper API Key Set: {'Yes' if cls.SERPER_API_KEY else 'No'}")
        print("="*50 + "\n")
