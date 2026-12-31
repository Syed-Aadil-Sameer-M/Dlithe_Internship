from supabase import Client, create_client

from app.core.config import Settings
from app.repositories.protocols import SupabaseClientProtocol


def create_supabase_client(
    settings: Settings | None = None,
) -> SupabaseClientProtocol:
    config = settings or Settings.from_environment()
    if not config.supabase_url or not config.supabase_service_role_key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required for database access."
        )
    client: Client = create_client(config.supabase_url, config.supabase_service_role_key)
    return client
