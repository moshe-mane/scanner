import json
import yfinance as yf
import pandas as pd
import requests

def load_settings():
    with open("settings.json", "r", encoding="utf-8") as f:
        return json.load(f)

def send_alert(topic, title, message, tags="rotating_light,chart_with_upwards_trend"):
    if not topic or "הכנס_כאן" in topic:
        print("שגיאה: לא הוגדר שם ערוץ ntfy בקובץ settings.json")
        return
    url = f"https://ntfy.sh{topic}"
    headers = {
        "Title": title.encode("utf-8"),
        "Priority": "urgent",
        "Tags": tags
    }
    requests.post(url, data=message.encode("utf-8"), headers=headers)

def calculate_indicators(df, cfg):
    df['EMA_FAST'] = df['Close'].ewm(span=cfg['ema_fast'], adjust=False).mean()
    df['EMA_SLOW'] = df['Close'].ewm(span=cfg['ema_slow'], adjust=False).mean()
    df['EMA_TREND'] = df['Close'].ewm(span=cfg['ema_trend'], adjust=False).mean()

    ema_m_fast = df['Close'].ewm(span=cfg['macd_fast'], adjust=False).mean()
    ema_m_slow = df['Close'].ewm(span=cfg['macd_slow'], adjust=False).mean()
    df['MACD'] = ema_m_fast - ema_m_slow
    df['MACD_SIGNAL'] = df['MACD'].ewm(span=cfg['macd_signal'], adjust=False).mean()

    delta = df['Close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=cfg['rsi_period']).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=cfg['rsi_period']).mean()
    rs = gain / loss
    df['RSI'] = 100 - (100 / (1 + rs))

    high_low = df['High'] - df['Low']
    high_close = (df['High'] - df['Close'].shift()).abs()
    low_close = (df['Low'] - df['Close'].shift()).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    df['ATR'] = true_range.rolling(14).mean()
    return df

def analyze_symbol(symbol, timeframe, cfg, topic):
    try:
        df = yf.Ticker(symbol).history(period="5d", interval=timeframe)
        if len(df) < 60:
            return

        df = calculate_indicators(df, cfg)
        prev = df.iloc[-3]
        curr = df.iloc[-2]

        price = round(float(curr['Close']), 2)
        atr = float(curr['ATR'])
        rsi = round(float(curr['RSI']), 1)
        macd = round(float(curr['MACD']), 3)

        # בדיקת איתות קנייה (LONG)
        bullish_cross = (prev['EMA_FAST'] <= prev['EMA_SLOW']) and (curr['EMA_FAST'] > curr['EMA_SLOW'])
        trend_ok_buy = (price > curr['EMA_TREND']) if cfg['use_ema_trend_filter'] else True
        macd_ok_buy = (curr['MACD'] > 0 and curr['MACD'] > curr['MACD_SIGNAL']) if cfg['require_macd_above_zero'] else (curr['MACD'] > curr['MACD_SIGNAL'])
        rsi_ok_buy = cfg['rsi_buy_min'] <= rsi <= cfg['rsi_buy_max']

        if bullish_cross and trend_ok_buy and macd_ok_buy and rsi_ok_buy:
            sl = round(price - (1.5 * atr), 2)
            tp = round(price + (2.5 * atr), 2)
            msg = (
                f"מניה/מדד: {symbol} | גרף: {timeframe}\n"
                f"מחיר נוכחי: ${price}\n"
                f"יעד רווח (TP): ${tp}\n"
                f"סטופ לוס (SL): ${sl}\n"
                f"נתונים: RSI={rsi} | MACD={macd}"
            )
            send_alert(topic, f"איתות קנייה (LONG) - {symbol}", msg)

        # בדיקת איתות מכירה / שורט (SHORT)
        bearish_cross = (prev['EMA_FAST'] >= prev['EMA_SLOW']) and (curr['EMA_FAST'] < curr['EMA_SLOW'])
        trend_ok_sell = (price < curr['EMA_TREND']) if cfg['use_ema_trend_filter'] else True
        macd_ok_sell = (curr['MACD'] < 0 and curr['MACD'] < curr['MACD_SIGNAL']) if cfg['require_macd_above_zero'] else (curr['MACD'] < curr['MACD_SIGNAL'])
        rsi_ok_sell = cfg['rsi_sell_min'] <= rsi <= cfg['rsi_sell_max']

        if bearish_cross and trend_ok_sell and macd_ok_sell and rsi_ok_sell:
            sl = round(price + (1.5 * atr), 2)
            tp = round(price - (2.5 * atr), 2)
            msg = (
                f"מניה/מדד: {symbol} | גרף: {timeframe}\n"
                f"מחיר נוכחי: ${price}\n"
                f"יעד רווח (TP): ${tp}\n"
                f"סטופ לוס (SL): ${sl}\n"
                f"נתונים: RSI={rsi} | MACD={macd}"
            )
            send_alert(topic, f"איתות מכירה / שורט (SHORT) - {symbol}", msg, tags="rotating_light,chart_with_downwards_trend")

    except Exception as e:
        print(f"שגיאה בבדיקת {symbol}: {e}")

def check_price_alerts(price_alerts, topic):
    for alert in price_alerts:
        symbol = alert.get("symbol")
        if not symbol:
            continue
        try:
            df = yf.Ticker(symbol).history(period="1d", interval="1m")
            if df.empty:
                continue
            curr_price = round(float(df.iloc[-1]['Close']), 2)
            prev_price = round(float(df.iloc[-2]['Close']), 2) if len(df) > 1 else curr_price

            above = alert.get("above")
            below = alert.get("below")

            if above and prev_price < above <= curr_price:
                send_alert(topic, f"התראת מחיר גבוה - {symbol}", f"המחיר של {symbol} חצה כלפי מעלה את ${above} (מחיר נוכחי: ${curr_price})", tags="bell")
            if below and prev_price > below >= curr_price:
                send_alert(topic, f"התראת מחיר נמוך - {symbol}", f"המחיר של {symbol} ירד מתחת ל-${below} (מחיר נוכחי: ${curr_price})", tags="bell")
        except Exception as e:
            print(f"שגיאה בהתראת מחיר עבור {symbol}: {e}")

def main():
    settings = load_settings()
    topic = settings["ntfy_topic"]
    timeframe = settings["timeframe"]
    cfg = settings["indicators"]

    symbols_to_scan = set()
    if settings.get("single_stock"):
        symbols_to_scan.add(settings["single_stock"].upper())
    if settings.get("scan_watchlist"):
        for s in settings.get("watchlist", []):
            symbols_to_scan.add(s.upper())

    for symbol in symbols_to_scan:
        analyze_symbol(symbol, timeframe, cfg, topic)

    check_price_alerts(settings.get("price_alerts", []), topic)

if __name__ == "__main__":
    main()
