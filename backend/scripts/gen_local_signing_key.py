"""Create the ES256 signing key used by the local Supabase Auth container.

Local development only. The hosted project manages its own keys.
"""

import base64
import json
import uuid
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec

TARGET = Path(__file__).resolve().parents[2] / "supabase" / "signing_keys.json"


def _b64(number: int) -> str:
    return base64.urlsafe_b64encode(number.to_bytes(32, "big")).rstrip(b"=").decode()


def main() -> None:
    if TARGET.exists() and json.loads(TARGET.read_text() or "[]"):
        print("signing key already exists, leaving it unchanged")
        return
    private = ec.generate_private_key(ec.SECP256R1()).private_numbers()
    key = {
        "kty": "EC",
        "kid": str(uuid.uuid4()),
        "use": "sig",
        "key_ops": ["sign", "verify"],
        "alg": "ES256",
        "ext": True,
        "crv": "P-256",
        "x": _b64(private.public_numbers.x),
        "y": _b64(private.public_numbers.y),
        "d": _b64(private.private_value),
    }
    TARGET.write_text(json.dumps([key], indent=2))
    TARGET.chmod(0o600)
    print("signing key written")


if __name__ == "__main__":
    main()
