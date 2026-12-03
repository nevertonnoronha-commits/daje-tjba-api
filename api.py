import sys, os, webbrowser, threading, time
sys.path.insert(0, os.path.dirname(__file__))

from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from consulta_daje import consultar_daje

app = FastAPI(title="DAJE TJBA API", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/consultar")
def consultar(
    emissor: str = Query(...),
    serie: str = Query(...),
    numero: str = Query(...),
):
    if not emissor.isdigit() or not serie.isdigit() or not numero.isdigit():
        raise HTTPException(status_code=400, detail="emissor, serie e numero devem ser numéricos")
    resultado = consultar_daje(emissor, serie, numero)
    if not resultado.get("sucesso"):
        raise HTTPException(status_code=422, detail=resultado.get("mensagem", "Erro desconhecido"))
    return resultado


# Serve o build do React (pasta dist/) se existir
_DIST = os.path.join(os.path.dirname(__file__), "dist")

if os.path.isdir(_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(_DIST, "assets")), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str = ""):
        # Arquivos estáticos com extensão → serve direto; qualquer outra rota → index.html
        candidate = os.path.join(_DIST, full_path)
        if full_path and os.path.isfile(candidate):
            return FileResponse(candidate)
        return FileResponse(os.path.join(_DIST, "index.html"))
else:
    @app.get("/", include_in_schema=False)
    def root():
        return {"status": "ok", "uso": "/consultar?emissor=1583&serie=002&numero=155347",
                "nota": "Coloque o build do React na pasta dist/ para servir o app aqui."}


def _abrir_navegador():
    time.sleep(1.5)
    webbrowser.open("http://localhost:8000")


if __name__ == "__main__":
    import uvicorn
    threading.Thread(target=_abrir_navegador, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
