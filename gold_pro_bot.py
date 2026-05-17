import ccxt
import pandas as pd
import numpy as np
import time
import requests
import logging
from datetime import datetime

# ================== CONFIG ==================
BOT_TOKEN = 'PASTE_YOUR_BOT_TOKEN_HERE'
CHAT_ID = 'PASTE_YOUR_CHAT_ID_HERE'

SYMBOL = 'XAUUSDT'
exchange = ccxt.binance({'enableRateLimit': True})

# Trading Settings
RISK_PERCENT = 1.0          # % of account to risk per trade
ACCOUNT_BALANCE = 10000.0   # Update with your real balance (USDT)

# Bot Sensitivity
SWING_LENGTH = 8
MIN_ZONE_STRENGTH = 3
BACKTEST_MODE = False       # Set True to run historical backtest (last 7 days)

# Logging
logging.basicConfig(filename='gold_bot_log.txt', level=logging.INFO, 
                    format='%(asctime)s - %(message)s')
# ===========================================

def send_telegram(message, photo_url=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {'chat_id': CHAT_ID, 'text': message, 'parse_mode': 'HTML'}
    requests.post(url, data=payload)
    
    if photo_url:
        try:
            photo_url_api = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
            requests.post(photo_url_api, data={'chat_id': CHAT_ID, 'photo': photo_url, 'caption': message})
        except:
            pass

def fetch_ohlcv(timeframe, limit=300):
    bars = exchange.fetch_ohlcv(SYMBOL, timeframe, limit=limit)
    df = pd.DataFrame(bars, columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    df['ts'] = pd.to_datetime(df['ts'], unit='ms')
    return df

def find_swings(df, length=SWING_LENGTH):
    df = df.copy()
    df['swing_high'] = df['high'] == df['high'].rolling(length*2+1, center=True).max()
    df['swing_low'] = df['low'] == df['low'].rolling(length*2+1, center=True).min()
    return df

def detect_direction_and_poi(df_1h):
    df = find_swings(df_1h)
    highs = df[df['swing_high']]['high'].tail(6).values
    lows = df[df['swing_low']]['low'].tail(6).values
    
    if len(highs) < 3 or len(lows) < 3:
        return None, None, None, None, None
    
    is_bullish = highs[-1] > highs[-2] and lows[-1] > lows[-2]
    
    # Auto POI (strong base zone)
    if is_bullish:
        recent_low_idx = df['low'].tail(120).idxmin()
        zone_low = df['low'].iloc[recent_low_idx:recent_low_idx+12].min()
        zone_high = df['high'].iloc[recent_low_idx:recent_low_idx+12].max()
        poi_low = zone_low
        poi_high = zone_high + (zone_high - zone_low) * 0.25
    else:
        recent_high_idx = df['high'].tail(120).idxmax()
        zone_high = df['high'].iloc[recent_high_idx:recent_high_idx+12].max()
        zone_low = df['low'].iloc[recent_high_idx:recent_high_idx+12].min()
        poi_low = zone_low - (zone_high - zone_low) * 0.25
        poi_high = zone_high
    
    eq = (df['high'].tail(60).max() + df['low'].tail(60).min()) / 2
    return is_bullish, poi_low, poi_high, eq, df

def strong_rejection(df, bullish):
    last = df.iloc[-1]
    prev = df.iloc[-2]
    body = abs(last['close'] - last['open'])
    rng = last['high'] - last['low']
    if bullish:
        return (last['close'] > last['open'] and body >= 0.6 * rng) or (last['low'] < prev['low'])
    else:
        return (last['close'] < last['open'] and body >= 0.6 * rng) or (last['high'] > prev['high'])

def check_execution(df, bullish):
    if len(df) < 15: return False
    rejection = strong_rejection(df, bullish)
    bias_break = (bullish and df['close'].iloc[-1] > df['high'].iloc[-2]) or \
                 (not bullish and df['close'].iloc[-1] < df['low'].iloc[-2])
    return rejection and bias_break

# ===================== MAIN LOOP =====================
print("🚀 FULLY AUTO PRO Gold Bot STARTED (with logging + risk sizing)")
send_telegram(f"🚀 <b>PRO Gold Bot LIVE!</b>\nMode: {'BACKTEST' if BACKTEST_MODE else 'LIVE'}\nRisk {RISK_PERCENT}% per trade")

last_alert = 0

while True:
    try:
        now = time.time()
        if now - last_alert < 300:  # cooldown
            time.sleep(30)
            continue

        df_1h = fetch_ohlcv('1h', 400 if BACKTEST_MODE else 300)
        df_15m = fetch_ohlcv('15m')
        df_5m = fetch_ohlcv('5m')
        
        current_price = float(df_15m['close'].iloc[-1])
        
        is_bullish, poi_low, poi_high, eq, df_1h_full = detect_direction_and_poi(df_1h)
        if poi_low is None:
            time.sleep(60)
            continue

        in_poi = poi_low <= current_price <= poi_high
        in_correct_area = (is_bullish and current_price <= eq) or (not is_bullish and current_price >= eq)

        if in_poi and in_correct_area:
            if check_execution(df_15m, is_bullish) and check_execution(df_5m, is_bullish):
                direction = "🟢 LONG" if is_bullish else "🔴 SHORT"
                entry = round(current_price, 2)
                zone_size = round(poi_high - poi_low, 2)
                sl_dist = round(zone_size * 1.15, 2)
                sl_price = round(entry - sl_dist if is_bullish else entry + sl_dist, 2)
                tp_price = round(entry + (sl_dist * 3) if is_bullish else entry - (sl_dist * 3), 2)
                
                # Risk-based position sizing
                risk_amount = ACCOUNT_BALANCE * (RISK_PERCENT / 100)
                tick_value = 1.0  # XAUUSDT ~$1 per point per unit
                quantity = round(risk_amount / sl_dist, 3)
                
                alert = f"""🚨 <b>PRO AUTO A+ GOLD SETUP!</b>

{direction} {SYMBOL}
Time: {datetime.now().strftime('%Y-%m-%d %H:%M')}

✅ 1H Auto Direction + POI
✅ 15min + 5min Confluences

Price: {entry}
SL: {sl_price} ({sl_dist} points)
TP (3R): {tp_price}

Risk: ${risk_amount:.2f} ({RISK_PERCENT}%)
Quantity: {quantity} units (~${quantity*entry:.0f} notional)

Log saved | Bot running 24/7"""

                send_telegram(alert)
                logging.info(f"ALERT SENT | {direction} at {entry} | POI {poi_low}-{poi_high}")
                print(f"✅ ALERT SENT → {direction} at {entry}")
                last_alert = now

        time.sleep(30)
        
    except Exception as e:
        logging.error(f"Error: {e}")
        print("Error:", e)
        time.sleep(60)