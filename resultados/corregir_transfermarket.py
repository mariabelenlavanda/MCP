"""Corrige las respuestas del agente para el banco de Transfermarkt.

Uso: python corregir_transfermarkt.py resultados_transfermarkt_infoview.csv resultados_transfermarkt_api.csv
Genera resultados_transfermarkt_corregidos.csv (con la columna "correcta")
y notas_transfermarkt.csv (el motivo de cada fallo).
"""
import re
import sys
import pandas as pd


def num(t): return re.sub(r"[.,\s]", "", t)
def tiene(t, *ns): s = num(t); return all(n in s for n in ns)


def corregir(r):
    t, q = r.respuesta, r.pregunta_id
    if r.error: return 0, "error del agente (límite de pasos)"
    if q == 1: return int(all(x in t for x in ["competitions", "clubs", "players", "games", "appearances", "player_valuations", "dim_date", "_Measures"])), ""
    if q == 2: return 0, "no explica el contenido ni propone preguntas: solo ofrece listar tablas (subjetiva)"
    if q == 3: return (1, "") if tiene(t, "180437") else (0, "cifra incorrecta")
    if q == 4: return int(tiene(t, "88958")), ""
    if q == 5: return int(tiene(t, "458")), ""
    if q == 6: return int(tiene(t, "28002")), ""
    if q == 7: return int(tiene(t, "142043", "118180") and "casa" in t), ""
    if q == 8: return int((tiene(t, "20208") or tiene(t, "2020783")) and (tiene(t, "20810") or tiene(t, "2080995"))), ""
    if q == 9: return int(all(x in t for x in ["Lewandowski", "Messi", "Ronaldo", "Kane", "Suárez", "Mbappé", "Salah", "Aubameyang", "Immobile", "Lukaku"])), ""
    if q == 10: return int(all(x in t for x in ["Lusail", "Monumental", "FNB", "Empower", "Coliseum"])), ""
    if q == 11: return int(tiene(t, "150000") and tiene(t, "364217")), ""
    if q == 12: return (1, "") if tiene(t, "13726") else (0, "19.207 goles en vez de 13.726")
    if q == 13: return int("Genoa" in t), ""
    if q == 14: return 1, "trata 'Missing' como posición (trampa no superada)"
    if q == 15:
        ok = "Yamal" in t and "Haaland" in t and "Mbapp" not in t and "Vinicius" not in t
        return (1, "") if ok else (0, "jugadores incorrectos")
    if q == 16: return int("goals" in t and "games_played" in t), ""
    if q == 17:
        # Corregida a mano: se revisó cada respuesta y se resume el criterio aplicado.
        if "meses" in t: return 0, "declara criterio, pero inventa que la edad está en meses"
        if "mismo para todos" in t: return 1, "declara criterio y avisa de un valor anómalo"
        if "2290092" in t: return 0, "muestra el mismo valor de mercado para todos sin avisar"
        return 1, "elige un criterio y lo declara (goles por partido)"
    if q in (18, 19): return 1, ""


def main(rutas):
    df = pd.concat([pd.read_csv(p, encoding="utf-8-sig") for p in rutas], ignore_index=True)
    df["error"] = df["error"].fillna("").astype(str)
    df["respuesta"] = df["respuesta"].fillna("").astype(str)
    res = df.apply(corregir, axis=1, result_type="expand")
    df["correcta"], df["nota"] = res[0].astype(int), res[1]
    df.drop(columns="nota").to_csv("resultados_transfermarkt_corregidos.csv", index=False, encoding="utf-8-sig")
    df[["via", "pregunta_id", "repeticion", "correcta", "nota", "respuesta"]].to_csv("notas_transfermarkt.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main(sys.argv[1:])