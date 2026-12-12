"""Reinicio de la computadora de Oracle desde la nube (API de Oracle Cloud, petición firmada).

Secreto OCI_REINICIO (JSON): {"tenancy", "user", "fingerprint", "key" (PEM), "region", "instance"}.
El usuario de Oracle de esa clave solo tiene permiso para encender/reiniciar computadoras.
"""
import base64
import email.utils
import hashlib
import json
import os

import requests


def _conf():
    try:
        c = json.loads(os.environ.get("OCI_REINICIO", "") or "{}")
    except Exception:
        return None
    return c if all(c.get(k) for k in ("tenancy", "user", "fingerprint", "key", "region", "instance")) else None


def _firmar(c, metodo, host, ruta, cuerpo=b""):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    fecha = email.utils.formatdate(usegmt=True)
    h = {"date": fecha, "host": host}
    nombres = ["date", "(request-target)", "host"]
    if metodo in ("POST", "PUT"):
        h["content-type"] = "application/json"
        h["content-length"] = str(len(cuerpo))
        h["x-content-sha256"] = base64.b64encode(hashlib.sha256(cuerpo).digest()).decode()
        nombres += ["content-length", "content-type", "x-content-sha256"]
    lineas = [f"(request-target): {metodo.lower()} {ruta}" if n == "(request-target)" else f"{n}: {h[n]}" for n in nombres]
    llave = serialization.load_pem_private_key(c["key"].encode(), password=None)
    firma = base64.b64encode(llave.sign("\n".join(lineas).encode(), padding.PKCS1v15(), hashes.SHA256())).decode()
    key_id = f"{c['tenancy']}/{c['user']}/{c['fingerprint']}"
    h["authorization"] = (f'Signature version="1",keyId="{key_id}",algorithm="rsa-sha256",'
                          f'headers="{" ".join(nombres)}",signature="{firma}"')
    return h


def _llamar(metodo, ruta, cuerpo=b""):
    c = _conf()
    if not c:
        return None
    host = f"iaas.{c['region']}.oraclecloud.com"
    r = requests.request(metodo, f"https://{host}{ruta}", data=cuerpo or None,
                         headers=_firmar(c, metodo, host, ruta, cuerpo), timeout=60)
    return r


def estado():
    """Estado de la computadora (RUNNING, STOPPED, ...) o None."""
    c = _conf()
    if not c:
        return None
    r = _llamar("GET", f"/20160918/instances/{c['instance']}")
    return r.json().get("lifecycleState") if r is not None and r.ok else None


def revivir():
    """Si está apagada la enciende; si está prendida pero no responde, la reinicia. Devuelve texto o None."""
    c = _conf()
    if not c:
        return None
    st = estado()
    accion = "START" if st in ("STOPPED", "STOPPING") else "RESET"
    r = _llamar("POST", f"/20160918/instances/{c['instance']}?action={accion}")
    if r is not None and r.ok:
        return "la encendí" if accion == "START" else "la reinicié"
    return None
