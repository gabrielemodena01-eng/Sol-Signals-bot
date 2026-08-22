
import os
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timezone

SYMBOL = "SOLUSDT"
ACCOUNT_EUR = 20.0
RISK_PCT = 0.02
MAX_LEVERAGE = 3.0
ATR_MULTIPLIER = 1.2

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
BINANCE_URL = "https://api.binance.com/api/v3/klines"
TG = f"https://api.telegram.org/bot{TOKEN}"


def klines(interval, limit=250):
    r = requests.get(BINANCE_URL, params={"symbol": SYMBOL, "interval": interval, "limit": limit}, timeout=15)
    r.raise_for_status()
    raw = r.json()
    cols = ["open_time","open","high","low","close","volume","close_time","quote_volume",
            "trades","taker_base","taker_quote","ignore"]
    df = pd.DataFrame(raw, columns=cols)
    for c in ["open","high","low","close","volume"]:
        df[c] = pd.to_numeric(df[c])
    return df


def indicators(df):
    df = df.copy()
    df["ema20"] = df.close.ewm(span=20, adjust=False).mean()
    df["ema50"] = df.close.ewm(span=50, adjust=False).mean()
    df["ema200"] = df.close.ewm(span=200, adjust=False).mean()

    d = df.close.diff()
    gain = d.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df["rsi"] = 100 - 100 / (1 + rs)

    tr = pd.concat([
        df.high - df.low,
        (df.high - df.close.shift()).abs(),
        (df.low - df.close.shift()).abs()
    ], axis=1).max(axis=1)
    df["atr"] = tr.ewm(span=14, adjust=False).mean()
    df["vol_ma"] = df.volume.rolling(20).mean()
    df["vol_ratio"] = df.volume / df.vol_ma
    return df


def discover_chat_id():
    global CHAT_ID
    if CHAT_ID:
        return CHAT_ID
    data = requests.get(f"{TG}/getUpdates", params={"limit": 20, "allowed_updates": "message"}, timeout=15).json()
    for item in reversed(data.get("result", [])):
        msg = item.get("message")
        if msg and msg.get("chat", {}).get("id"):
            CHAT_ID = str(msg["chat"]["id"])
            return CHAT_ID
    return ""


def send(text):
    chat = discover_chat_id()
    if not chat:
        print("No chat ID yet. Open the Telegram bot and send /start.")
        return
    requests.post(f"{TG}/sendMessage", data={"chat_id": chat, "text": text}, timeout=15).raise_for_status()


def signal():
    f5 = indicators(klines("5m")).iloc[-2]
    f15 = indicators(klines("15m")).iloc[-2]
    f1 = indicators(klines("1h")).iloc[-2]

    long_s = short_s = 0

    if f1.ema20 > f1.ema50 > f1.ema200: long_s += 2
    if f1.ema20 < f1.ema50 < f1.ema200: short_s += 2
    if f15.ema20 > f15.ema50: long_s += 1
    if f15.ema20 < f15.ema50: short_s += 1
    if f5.ema20 > f5.ema50: long_s += 1
    if f5.ema20 < f5.ema50: short_s += 1
    if 52 <= f5.rsi <= 68: long_s += 1
    if 32 <= f5.rsi <= 48: short_s += 1

    if f5.vol_ratio >= 1.20:
        if f5.close > f5.open: long_s += 1
        if f5.close < f5.open: short_s += 1

    if f5.rsi > 72: long_s -= 2
    if f5.rsi < 28: short_s -= 2

    price = float(f5.close)
    atr = float(f5.atr)

    if long_s >= 5 and long_s >= short_s + 2:
        side, score = "LONG", long_s
    elif short_s >= 5 and short_s >= long_s + 2:
        side, score = "SHORT", short_s
    else:
        return None

    stop_dist = max(atr * ATR_MULTIPLIER, price * 0.006)
    stop_pct = stop_dist / price
    risk = ACCOUNT_EUR * RISK_PCT
    notional = min(ACCOUNT_EUR * MAX_LEVERAGE, risk / stop_pct)
    leverage = max(1.0, notional / ACCOUNT_EUR)
    loss = notional * stop_pct

    if side == "LONG":
        sl, tp1, tp2 = price-stop_dist, price+1.5*stop_dist, price+2.2*stop_dist
    else:
        sl, tp1, tp2 = price+stop_dist, price-1.5*stop_dist, price-2.2*stop_dist

    return (
        f"{'🟢' if side=='LONG' else '🔴'} SOL {side}\n"
        f"Entry: ${price:.2f}\n"
        f"SL: ${sl:.2f}\n"
        f"TP1: ${tp1:.2f}\n"
        f"TP2: ${tp2:.2f}\n\n"
        f"RSI 5m: {f5.rsi:.1f}\n"
        f"Score: {score}/7\n"
        f"Max leva: {leverage:.1f}x\n"
        f"Positione: €{notional:.2f}\n"
        f"Rischio SL: ~€{loss:.2f}\n\n"
        f"⚠️ Segnale, non esecuzione automatica.\n"
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
    )


if __name__ == "__main__":
    msg = signal()
    if msg:
        print(msg)
        send(msg)
    else:
        print("NO TRADE")
