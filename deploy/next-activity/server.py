from pathlib import Path

from next_activity.api import create_app as create_upstream_app


def create_app():
    # Pass only the mounted credential; never inherit a token from the environment.
    token = Path("/run/secrets/next_activity_token").read_text(encoding="ascii").removesuffix("\n")
    return create_upstream_app(service_token=token)
