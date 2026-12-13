import time
import click
import requests


def mostrar_error_respuesta(resp):
    try:
        detalle = resp.json().get("error", resp.text)
    except ValueError:
        detalle = resp.text
    click.secho(f"Error HTTP {resp.status_code}: {detalle}", fg="red", err=True)
    raise SystemExit(1)


def esperar_resultado(base_url, auth, job_id, intervalo=2.0):
    """Consulta periódicamente el estado hasta alcanzar el 100%."""
    while True:
        try:
            resp = requests.get(f"{base_url}/api/v1/trabajos/{job_id}", auth=auth, timeout=10)
        except requests.RequestException as e:
            click.secho(f"Error de conexión con la API: {e}", fg="red", err=True)
            raise SystemExit(1)

        if resp.status_code != 200:
            mostrar_error_respuesta(resp)

        datos = resp.json()
        progreso = datos.get("progreso", 0)
        if progreso < 100:
            click.echo(f"  Progreso de {job_id}: {progreso}%")
            time.sleep(intervalo)
        else:
            resultado = datos.get("resultado", [])
            media = sum(resultado) / len(resultado) if resultado else 0.0
            click.secho(f"Trabajo completado (100%) -> Resultado: {resultado}", fg="green")
            click.echo(f"Nota media estimada: {media:.2f} / 5.00")
            return


@click.group()
@click.option(
    "--url",
    default="http://127.0.0.1:5000",
    envvar="ANRI_API_URL",
    show_default=True,
    help="URL base de la API.",
)
@click.option(
    "-u",
    "--usuario",
    default="admin",
    envvar="API_USER",
    show_default=True,
    help="Usuario para autenticación HTTP Basic.",
)
@click.option(
    "-p",
    "--password",
    default="anri2026",
    envvar="API_PASSWORD",
    show_default=True,
    help="Contraseña para autenticación HTTP Basic.",
)
@click.pass_context
def cli(ctx, url, usuario, password):
    """Cliente CLI para el servicio de análisis de sentimiento ANRI."""
    ctx.ensure_object(dict)
    ctx.obj["url"] = url.rstrip("/")
    ctx.obj["auth"] = (usuario, password)


@cli.command()
@click.option("--producto", default="Producto sin especificar", show_default=True, help="Nombre del producto.")
@click.option("-r", "--resena", "resenas", multiple=True, help="Texto de una reseña (se puede repetir).")
@click.option("--archivo", type=click.Path(exists=True, dir_okay=False), help="Fichero de texto con una reseña por línea.")
@click.option("-w", "--esperar", is_flag=True, help="Esperar y mostrar el progreso hasta finalizar.")
@click.pass_context
def enviar(ctx, producto, resenas, archivo, esperar):
    """Envía un nuevo lote de reseñas a la API."""
    lista_resenas = list(resenas)
    if archivo:
        with open(archivo, "r", encoding="utf-8") as f:
            lista_resenas.extend(linea.strip() for linea in f if linea.strip())

    if not lista_resenas:
        click.secho("Debes indicar al menos una reseña con -r/--resena o --archivo.", fg="yellow", err=True)
        raise SystemExit(1)

    payload = {"producto": producto, "resenas": lista_resenas}
    try:
        resp = requests.post(
            f"{ctx.obj['url']}/api/v1/trabajos",
            json=payload,
            auth=ctx.obj["auth"],
            timeout=10,
        )
    except requests.RequestException as e:
        click.secho(f"Error de conexión con la API: {e}", fg="red", err=True)
        raise SystemExit(1)

    if resp.status_code != 202:
        mostrar_error_respuesta(resp)

    datos = resp.json()
    job_id = datos["job_id"]
    click.secho(f"Trabajo encolado correctamente. ID: {job_id}", fg="cyan")

    if esperar:
        esperar_resultado(ctx.obj["url"], ctx.obj["auth"], job_id)


@cli.command()
@click.argument("job_id")
@click.option("-w", "--esperar", is_flag=True, help="Seguir consultando hasta que termine.")
@click.pass_context
def estado(ctx, job_id, esperar):
    """Consulta el estado o resultado de un trabajo por su JOB_ID."""
    if esperar:
        esperar_resultado(ctx.obj["url"], ctx.obj["auth"], job_id)
        return

    try:
        resp = requests.get(
            f"{ctx.obj['url']}/api/v1/trabajos/{job_id}",
            auth=ctx.obj["auth"],
            timeout=10,
        )
    except requests.RequestException as e:
        click.secho(f"Error de conexión con la API: {e}", fg="red", err=True)
        raise SystemExit(1)

    if resp.status_code != 200:
        mostrar_error_respuesta(resp)

    datos = resp.json()
    progreso = datos.get("progreso", 0)
    if progreso < 100:
        click.echo(f"Trabajo {job_id} en curso: {progreso}%")
    else:
        click.secho(f"Trabajo {job_id} completado (100%)", fg="green")
        click.echo(f"Resultado: {datos.get('resultado')}")


@cli.command()
@click.pass_context
def historial(ctx):
    """Muestra el historial de trabajos completados en MariaDB."""
    try:
        resp = requests.get(
            f"{ctx.obj['url']}/api/v1/historial",
            auth=ctx.obj["auth"],
            timeout=10,
        )
    except requests.RequestException as e:
        click.secho(f"Error de conexión con la API: {e}", fg="red", err=True)
        raise SystemExit(1)

    if resp.status_code != 200:
        mostrar_error_respuesta(resp)

    datos = resp.json()
    registros = datos.get("historial", [])
    if not registros:
        click.echo("No hay trabajos registrados en el historial.")
        return

    click.secho(f"Historial de trabajos ({datos.get('total', len(registros))}):", fg="cyan", bold=True)
    for item in registros:
        click.echo(
            f"- [{item['fecha_completado']}] {item['job_id']} | "
            f"{item['producto']} ({item['num_resenas']} reseñas) | "
            f"Media: {item['nota_media']:.2f} | Resultado: {item['resultado']}"
        )


@cli.command()
@click.argument("job_id", required=False)
@click.option("--historial", "es_historial", is_flag=True, help="Descarga el historial completo de MariaDB en CSV.")
@click.option("-o", "--salida", type=click.Path(dir_okay=False), help="Ruta del archivo CSV de salida.")
@click.pass_context
def exportar(ctx, job_id, es_historial, salida):
    """Descarga en formato CSV el resultado de un trabajo o el historial completo."""
    if bool(job_id) == bool(es_historial):
        click.secho("Indica un JOB_ID o usa --historial (pero no ambos).", fg="yellow", err=True)
        raise SystemExit(1)

    if es_historial:
        endpoint = f"{ctx.obj['url']}/api/v1/historial/csv"
        nombre_archivo = salida or "historial_anri.csv"
    else:
        endpoint = f"{ctx.obj['url']}/api/v1/trabajos/{job_id}/csv"
        nombre_archivo = salida or f"trabajo_{job_id[:8]}.csv"

    try:
        resp = requests.get(endpoint, auth=ctx.obj["auth"], timeout=10)
    except requests.RequestException as e:
        click.secho(f"Error de conexión con la API: {e}", fg="red", err=True)
        raise SystemExit(1)

    if resp.status_code != 200:
        mostrar_error_respuesta(resp)

    with open(nombre_archivo, "wb") as f:
        f.write(resp.content)

    click.secho(f"CSV descargado correctamente en: {nombre_archivo}", fg="green")


if __name__ == "__main__":
    cli()
