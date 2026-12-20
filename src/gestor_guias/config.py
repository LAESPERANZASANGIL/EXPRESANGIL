from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib


BASE_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class GmailSettings:
    credentials_file: Path
    token_file: Path
    timezone: str
    senders: list[str]


@dataclass(frozen=True)
class PathSettings:
    attachments_dir: Path
    output_dir: Path
    database_file: Path


@dataclass(frozen=True)
class ExcelSettings:
    columns: list[str]
    editable_columns: list[str]


@dataclass(frozen=True)
class OficinaSettings:
    nombre: str
    admin_name: str
    # Datos que se le muestran al cliente final en la consulta publica.
    direccion: str = ""
    telefono: str = ""
    # Punto de partida de la ruta de reparto cuando el celular del repartidor
    # no da su ubicacion. Vacios = centro de San Gil.
    latitud: float | None = None
    longitud: float | None = None


@dataclass(frozen=True)
class RespaldoExternoSettings:
    """Copia del respaldo fuera del disco del servidor, por comando."""

    activo: bool
    comando: str
    horas: int


@dataclass(frozen=True)
class ServidorSettings:
    cert_file: Path | None
    key_file: Path | None


@dataclass(frozen=True)
class Settings:
    gmail: GmailSettings
    paths: PathSettings
    excel: ExcelSettings
    oficina: OficinaSettings
    servidor: ServidorSettings
    respaldo_externo: RespaldoExternoSettings


def _project_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else BASE_DIR / path


def _coordenada(value) -> float | None:
    """Latitud o longitud de settings.toml; vacia o invalida = sin configurar."""
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def load_settings(config_file: str | Path = "config/settings.toml") -> Settings:
    config_path = _project_path(str(config_file))
    if not config_path.exists():
        raise FileNotFoundError(
            f"No existe {config_path}. Copia config/settings.example.toml como config/settings.toml."
        )

    with config_path.open("rb") as file:
        raw = tomllib.load(file)

    gmail = raw["gmail"]
    paths = raw["paths"]
    excel = raw["excel"]
    oficina = raw.get("oficina", {})
    servidor = raw.get("servidor", {})
    externo = raw.get("respaldo_externo", {})

    cert_file = str(servidor.get("cert_file", "")).strip()
    key_file = str(servidor.get("key_file", "")).strip()

    return Settings(
        gmail=GmailSettings(
            credentials_file=_project_path(gmail["credentials_file"]),
            token_file=_project_path(gmail["token_file"]),
            timezone=str(gmail.get("timezone", "America/Bogota")),
            senders=list(gmail["senders"]),
        ),
        paths=PathSettings(
            attachments_dir=_project_path(paths["attachments_dir"]),
            output_dir=_project_path(paths["output_dir"]),
            database_file=_project_path(paths["database_file"]),
        ),
        excel=ExcelSettings(
            columns=list(excel["columns"]),
            editable_columns=list(excel["editable_columns"]),
        ),
        oficina=OficinaSettings(
            nombre=str(oficina.get("nombre", "SAN GIL")),
            admin_name=str(oficina.get("admin_name", "JOHAN A. ORTIZ")),
            direccion=str(oficina.get("direccion", "")),
            telefono=str(oficina.get("telefono", "")),
            latitud=_coordenada(oficina.get("latitud")),
            longitud=_coordenada(oficina.get("longitud")),
        ),
        servidor=ServidorSettings(
            cert_file=_project_path(cert_file) if cert_file else None,
            key_file=_project_path(key_file) if key_file else None,
        ),
        respaldo_externo=RespaldoExternoSettings(
            activo=bool(externo.get("activo", False)),
            comando=str(externo.get("comando", "")),
            horas=max(1, int(externo.get("horas", 24))),
        ),
    )
