from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from consulta_daje import consultar_daje

app = FastAPI(title="DAJE TJBA API", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {"status": "ok", "uso": "/consultar?emissor=1583&serie=002&numero=155347"}


@app.get("/consultar")
def consultar(
    emissor: str = Query(..., description="Código do cartório emissor (ex: 1583)"),
    serie: str = Query(..., description="Série do DAJE (ex: 002)"),
    numero: str = Query(..., description="Número do DAJE (ex: 155347)"),
):
    if not emissor.isdigit() or not serie.isdigit() or not numero.isdigit():
        raise HTTPException(status_code=400, detail="emissor, serie e numero devem ser numéricos")

    resultado = consultar_daje(emissor, serie, numero)

    if not resultado.get("sucesso"):
        raise HTTPException(status_code=422, detail=resultado.get("mensagem", "Erro desconhecido"))

    return resultado
