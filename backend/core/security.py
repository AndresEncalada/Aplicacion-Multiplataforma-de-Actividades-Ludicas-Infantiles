"""
Módulo central de seguridad y control de acceso (OAuth2 Bearer / JWT HS256):
- Hashing PBKDF2-SHA256 compatible con auth_user de Django.
- JWT HS256 estricto por cabecera Authorization: Bearer (sin ?token= en URLs).
- Tokens efímeros de 60 segundos vinculados a un alumno específico para abrir reportes HTML/PDF.
- Validación anti-IDOR para garantizar que cada profesor solo acceda a sus propios alumnos.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.config import settings

JWT_ALGORITHM = "HS256"
PBKDF2_ITERATIONS = 260000

security_bearer = HTTPBearer(auto_error=False)


# =====================================================================
# 1. HASHING DE CONTRASEÑAS (PBKDF2-SHA256 compatible con Django)
# =====================================================================

def hashear_password(password: str, salt: Optional[str] = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    if not salt:
        salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    )
    hash_b64 = base64.b64encode(dk).decode("ascii").strip()
    return f"pbkdf2_sha256${iterations}${salt}${hash_b64}"


def verificar_password(password_plano: str, password_hash: str) -> bool:
    if not password_plano or not password_hash:
        return False
    try:
        partes = password_hash.split("$")
        if len(partes) != 4 or partes[0] != "pbkdf2_sha256":
            return False
        iterations = int(partes[1])
        salt = partes[2]
        calculado = hashear_password(password_plano, salt=salt, iterations=iterations)
        return hmac.compare_digest(calculado, password_hash)
    except Exception:
        return False


# =====================================================================
# 2. JWT (RFC 7519 - HS256)
# =====================================================================

def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    rem = len(data) % 4
    if rem > 0:
        data += "=" * (4 - rem)
    return base64.urlsafe_b64decode(data.encode("ascii"))


def _firmar_jwt(payload: Dict[str, Any]) -> str:
    header = {"alg": JWT_ALGORITHM, "typ": "JWT"}
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    mensaje = f"{header_b64}.{payload_b64}".encode("ascii")
    firma = hmac.new(settings.jwt_secret.encode("utf-8"), mensaje, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(firma)}"


def _verificar_jwt_raw(token: str) -> Dict[str, Any]:
    partes = token.split(".")
    if len(partes) != 3:
        raise ValueError("Formato de token JWT inválido")

    header_b64, payload_b64, firma_recibida_b64 = partes
    mensaje = f"{header_b64}.{payload_b64}".encode("ascii")
    firma_esperada = hmac.new(settings.jwt_secret.encode("utf-8"), mensaje, hashlib.sha256).digest()
    firma_esperada_b64 = _b64url_encode(firma_esperada)

    if not hmac.compare_digest(firma_recibida_b64, firma_esperada_b64):
        raise ValueError("Firma de token JWT inválida")

    payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    if payload.get("exp", 0) < int(time.time()):
        raise ValueError("El token de sesión ha expirado")
    return payload


def crear_jwt_token(profesor: Dict[str, Any], expires_delta: Optional[int] = None) -> str:
    ahora = int(time.time())
    ttl = settings.jwt_exp_seconds if expires_delta is None else expires_delta
    payload = {
        "sub": str(profesor["id"]),
        "profesor_id": int(profesor["id"]),
        "username": profesor.get("username", ""),
        "name": f"{profesor.get('first_name', '')} {profesor.get('last_name', '')}".strip(),
        "email": profesor.get("email", ""),
        "role": "admin" if profesor.get("username") == "admin" else "profesor",
        "scope": "access",
        "iat": ahora,
        "exp": ahora + ttl,
    }
    return _firmar_jwt(payload)


def decodificar_jwt_token(token: str) -> Dict[str, Any]:
    try:
        payload = _verificar_jwt_raw(token)
        if payload.get("scope", "access") != "access":
            raise ValueError("Tipo de token no válido para acceso general")
        return payload
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(err),
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales de autenticación inválidas. Inicie sesión nuevamente.",
            headers={"WWW-Authenticate": "Bearer"},
        )


# =====================================================================
# 3. TOKENS EFÍMEROS PARA REPORTES HTML/PDF (60s, vinculados al alumno)
# =====================================================================

def crear_token_reporte(nn_id: int, profesor_id: int, ttl: Optional[int] = None) -> str:
    ahora = int(time.time())
    exp = settings.report_token_exp_seconds if ttl is None else ttl
    payload = {
        "scope": "report_link",
        "nn_id": int(nn_id),
        "profesor_id": int(profesor_id),
        "jti": secrets.token_hex(8),
        "iat": ahora,
        "exp": ahora + exp,
    }
    return _firmar_jwt(payload)


def verificar_token_reporte(token: str, nn_id: int) -> Dict[str, Any]:
    try:
        payload = _verificar_jwt_raw(token)
        if payload.get("scope") != "report_link" or int(payload.get("nn_id", -1)) != int(nn_id):
            raise ValueError("Enlace de reporte no válido para este estudiante")
        return payload
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"El enlace del reporte expiró o no es válido: {err}",
        )


# =====================================================================
# 4. DEPENDENCIAS FASTAPI, ANTI-IDOR Y WEBSOCKETS
# =====================================================================

async def obtener_profesor_actual(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_bearer),
) -> Dict[str, Any]:
    """Valida exclusivamente cabecera Authorization: Bearer <jwt>."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado. Inicie sesión con su cuenta de profesor.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decodificar_jwt_token(credentials.credentials)


def verificar_propiedad_alumno(alumno: Dict[str, Any], profesor_actual: Dict[str, Any]) -> None:
    """Protección anti-IDOR: impide acceder a alumnos asignados a otro profesor."""
    if profesor_actual.get("role") == "admin" or profesor_actual.get("username") == "admin":
        return
    if int(alumno.get("usuario", -1)) != int(profesor_actual.get("profesor_id", -2)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para acceder a los datos de este estudiante.",
        )


async def validar_websocket_auth(websocket: WebSocket) -> Optional[Dict[str, Any]]:
    """
    Valida autenticación Bearer en WebSockets.
    Si FELPUDO_STRICT_WS_AUTH=true, rechaza conexiones sin JWT válido (código 1008).
    """
    auth_header = websocket.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        try:
            return decodificar_jwt_token(token)
        except HTTPException:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return None

    if settings.strict_ws_auth:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return None
    return {"profesor_id": 0, "username": "dev_local", "role": "profesor"}
