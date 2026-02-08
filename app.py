import streamlit as st
import pandas as pd
import pandas_ta as ta
from fyers_apiv3 import fyersModel
import requests
import time

# --- 1. CONFIGURATION & UI SETUP ---
st.set_page_config(page_title="Fyers Pro Screener", layout="wide")
st.title("🚀 NSE Stock Screener (Fyers v3)")

# Load secrets
try:
    CLIENT_ID = st.secrets["fyers_client_id"]
    SECRET_KEY = st.secrets["fyers_secret_key"]
    REDIRECT_URI = st.secrets["redirect_uri"]
except Exception as e:
    st.error("Secrets not found! Check your .streamlit/secrets.toml file.")
    st.stop()

# Initialize Session State
if "access_token" not in st.session_state:
    st.session_state.access_token = None

# --- 2. AUTHENTICATION SECTION ---
if not st.session_state.access_token:
    session = fyersModel.SessionModel(
        client_id=CLIENT_ID, secret_key=SECRET_KEY, 
        redirect_uri=REDIRECT_URI, response_type="code", grant_type="authorization_code"
    )
    auth_url = session.generate_authcode()
    
    st.subheader("🔐 Step 1: Authentication")
    col1, col2 = st.columns(2)
    
    with col1:
        st.info("Log in to Fyers and copy the code from the Google URL.")
        st.markdown(f'''<a href="{auth_url}" target="_blank">
            <button style="background-color:#FF4B4B;color:white;border:none;padding:12px 24px;border-radius:5px;cursor:pointer;font-weight:bold;">
            🔓 Open Fyers Login</button></a>''', unsafe_allow_html=True)

    with col2:
        auth_code_input = st.text_input("Paste the 'auth_code' here:")
        if st.button("Verify & Start App"):
            if auth_code_input:
                try:
                    session.set_token(auth_code_input)
                    response = session.generate_token()
                    if response.get("s") == "ok":
                        st.session_state.access_token = response["access_token"]
                        st.success("Authenticated Successfully!")
                        st.rerun()
                    else:
                        st.error(f"Fyers Error: {response.get('message')}")
                except Exception as e:
                    st.error(f"Error: {e}")
            else:
                st.warning("Please paste a code first.")
    st.stop()

# Initialize Fyers Instance
fyers = fyersModel.FyersModel(client_id=CLIENT_ID, token=st.session_state.access_token, log_path="")

# --- 3. DATA FETCHING FUNCTIONS ---
@st.cache_data(ttl=3600)
def get_symbol_list(universe):
    if universe == "Nifty 50":
        url = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
        return ["NSE:" + s + "-EQ" for s in pd.read_csv(url)['Symbol']]
    elif universe == "Nifty 100":
        url = "https://archives.nseindia.com/content/indices/ind_nifty100list.csv"
        return ["NSE:" + s + "-EQ" for s in pd.read_csv(url)['Symbol']]
    elif universe == "Nifty 500":
        url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
        return ["NSE:" + s + "-EQ" for s in pd.read_csv(url)['Symbol']]
    else: # ALL NSE STOCKS
        st.warning("Fetching all NSE stocks... this may take a moment.")
        url = "https://public.fyers.in/sym_details/NSE_EQ.csv"
        df = pd.read_csv(url, header=None)
        return df[1].tolist()

def get_technical_indicators(symbol):
    """Fetches historical data and calculates RSI and SMA"""
    data = {
        "symbol": symbol, "resolution": "D", "date_format": "1",
        "range_from": (pd.Timestamp.now() - pd.Timedelta(days=300)).strftime('%Y-%m-%d'),
        "range_to": pd.Timestamp.now().strftime('%Y-%m-%d'), "cont_flag": "1"
    }
    hist = fyers.history(data)
    if hist.get("s") == "ok":
        df = pd.DataFrame(hist['candles'], columns=['date', 'open', 'high', 'low', 'close', 'volume'])
        df['rsi'] = ta.rsi(df['close'], length=14)
        df['sma200'] = ta.sma(df['close'], length=200)
        return df.iloc[-1]['rsi'], df.iloc[-1]['sma200']
    return None, None

# --- 4. SIDEBAR SETTINGS ---
st.sidebar.header("Filter Settings")
universe_choice = st.sidebar.selectbox("Market Universe", ["Nifty 50", "Nifty 100", "Nifty 500", "ALL NSE STOCKS"])
min_rsi = st.sidebar.slider("Minimum RSI (Bullish)", 0, 100, 55)
min_change = st.sidebar.slider("Min Day Change %", -10.0, 10.0, 1.0)
enable_technicals = st.sidebar.checkbox("Include RSI & SMA (Slower)", value=True)

# --- 5. MAIN SCREENER LOGIC ---
if st.button("🔍 Run Screener"):
    symbols = get_symbol_list(universe_choice)
    final_results = []
    
    progress_bar = st.progress(0)
    status_text = st.empty()
    
    # Process in batches of 50 (Fyers Limit)
    for i in range(0, len(symbols), 50):
        batch = symbols[i : i+50]
        status_text.text(f"Scanning {i} to {i+len(batch)} of {len(symbols)}...")
        
        quotes = fyers.quotes({"symbols": ",".join(batch)})
        if quotes.get("s") == "ok":
            for stock in quotes['d']:
                try:
                    v = stock['v']
                    ltp = v.get('lp', 0)
                    chg = ((ltp - v.get('prev_close', 0)) / v.get('prev_close', 1)) * 100
                    
                    # Basic Price Filter
                    if chg >= min_change:
                        row = {
                            "Symbol": stock['n'],
                            "Price": ltp,
                            "Change %": round(chg, 2),
                            "Volume": v.get('v', 0)
                        }
                        
                        # Fetch RSI/SMA if enabled (Only for stocks passing the price filter)
                        if enable_technicals:
                            rsi, sma200 = get_technical_indicators(stock['n'])
                            if rsi and rsi >= min_rsi:
                                row["RSI"] = round(rsi, 2)
                                row["SMA 200"] = round(sma200, 2)
                                row["Above SMA200"] = ltp > sma200
                                final_results.append(row)
                            elif not rsi: # Fallback if history fails
                                final_results.append(row)
                        else:
                            final_results.append(row)
                except:
                    continue
        
        progress_bar.progress(min((i + 50) / len(symbols), 1.0))
        time.sleep(0.2) # Avoid hitting rate limits

    status_text.empty()
    
    # Display Results
    if final_results:
        df_final = pd.DataFrame(final_results)
        
        # Metrics
        c1, c2, c3 = st.columns(3)
        c1.metric("Universe Size", len(symbols))
        c2.metric("Matches Found", len(df_final))
        c3.metric("Avg Change %", f"{round(df_final['Change %'].mean(), 2)}%")
        
        st.dataframe(df_final.sort_values("Change %", ascending=False), use_container_width=True)
        
        # Download Button
        csv = df_final.to_csv(index=False).encode('utf-8')
        st.download_button("📥 Download Results as CSV", csv, "screened_stocks.csv", "text/csv")
    else:
        st.warning("No stocks matched your filters.")

# --- 6. LOGOUT ---
st.sidebar.markdown("---")
if st.sidebar.button("Log Out / Clear Session"):
    st.session_state.access_token = None
    st.rerun()