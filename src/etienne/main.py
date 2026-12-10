import os

from dotenv import load_dotenv
from loguru import logger
from spotipy import Spotify, SpotifyOAuth

from .api.app import init_app
from .assistant.laya_client import LayaClient
from .assistant.ollama_client import OllamaClient
from .config import load_config
from .home import Home
from .integrations import HomeAssistantClient, JellyfinClient, SpotifyClient

logger.info("Starting Etienne")

# Load env vars
load_dotenv()
try:
    config = load_config()
except FileNotFoundError as e:
    logger.error(e)
    raise SystemExit(1)
logger.info("Configuration loaded")

# Build spotify client
SPOTIFY_CLIENT = Spotify(
    auth_manager=SpotifyOAuth(
        client_id=os.getenv("SPOTIFY_CLIENT_ID"),
        client_secret=os.getenv("SPOTIFY_CLIENT_SECRET"),
        redirect_uri=os.getenv("SPOTIFY_REDIRECT_URI"),
        scope=(
            "user-read-playback-state user-modify-playback-state playlist-read-private"
        ),
    )
)
spotify_client = SpotifyClient(SPOTIFY_CLIENT)
logger.info("Spotify client configured")

# Build HA client
HOME_ASSISTANT_TOKEN = os.getenv("HA_TOKEN")
ha_client = HomeAssistantClient(config.home_assistant_url, HOME_ASSISTANT_TOKEN)
logger.info("Home Assistant client configured")

# Build the Jellyfin client only when the integration is configured.
jellyfin_client = None
if config.jellyfin is not None:
    jellyfin_token = os.getenv("JELLYFIN_TOKEN")
    if not jellyfin_token:
        logger.error("JELLYFIN_TOKEN is required when [jellyfin] is configured")
        raise SystemExit(1)

    jellyfin_client = JellyfinClient(config.jellyfin.url, jellyfin_token)
    logger.info("Jellyfin client configured")

# Build ollama client
ollama_client = OllamaClient(
    "qwen3.5:latest",
    "You're an assistant to help direct user requests to the right tool call on the server.",
    False,
)
laya_client = LayaClient()
logger.info("Ollama client configured")


# Build Home instance
home = Home(ha_client, spotify_client, config, jellyfin_client)
logger.info("Home instance created")

app = init_app(home, laya_client, ollama_client)
