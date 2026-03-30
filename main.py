import machine
import network
import ubinascii
import ujson
import utime
import ucryptolib
import urequests
import uhashlib
import usocket as socket
from machine import Pin, I2C, Timer
import ssd1306

# --- Configuration & Hardware ---
I2C_SDA = 21
I2C_SCL = 22
BTN_NEW_USER_PIN = 4
BTN_RESET_PIN = 5

# --- Hardware Setup ---
i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA))

display = None  # Start with no display
try:
    display = ssd1306.SSD1306_I2C(128, 64, i2c)
    print("Display found!")
except OSError:
    print("Display NOT found. Continuing in headless mode...")

btn_new_user = Pin(BTN_NEW_USER_PIN, Pin.IN, Pin.PULL_UP)
btn_reset = Pin(BTN_RESET_PIN, Pin.IN, Pin.PULL_UP)

# --- Global State ---
mac = ubinascii.hexlify(network.WLAN().config('mac'), ':').decode()
config = {"ssid": "", "pass": "", "token": "", "api_key": ""}
is_authorized = False
in_portal_mode = False
token_acquired_at = 0
last_transmit = 0
last_predict = 0
chart_data = [95] * 16  # Store last 16 SpO2 readings
danger_mode = False
latest_prediction = "Waiting..."

# --- Encryption Setup ---
AES_KEY = uhashlib.sha256(mac.encode('utf-8')).digest()

# --- Persistence ---
def load_config():
    global config, is_authorized
    try:
        with open("config.json", "r") as f:
            config = ujson.load(f)
            if config.get("token"): is_authorized = True
    except:
        pass

def save_config():
    with open("config.json", "w") as f:
        ujson.dump(config, f)

# --- UI Helpers ---
def update_screen(title, msg1, msg2=""):
    if display is None:
        print(f"[{title}] {msg1} | {msg2}") 
        return
    try:
        display.fill(0)
        display.text("--- " + title[:15] + " ---", 0, 0)
        display.text(msg1[:20], 0, 25)
        display.text(msg2[:20], 0, 40)
        display.show()
    except OSError:
        pass

def update_vitals_screen(spo2, hr, sys, dia):
    if display is None: return
    try:
        display.fill(0)
        display.text("-- PATIENT DATA --", 0, 0)
        display.text("SpO2: {}% HR: {}".format(spo2, hr), 0, 18)
        display.text("BP: {}/{}".format(sys, dia), 0, 32)
        
        if danger_mode:
            display.text("!! HIGH RISK !!", 10, 48)
            display.invert(1)
        else:
            display.text("AI Risk: " + latest_prediction, 0, 50)
            display.invert(0)
            
        display.show()
    except OSError:
        pass

def draw_chart(confidence):
    if display is None: return
    try:
        display.fill(0)
        display.text("AI Risk: " + str(confidence) + "%", 0, 0)
        chart_y = 60
        step = 128 // 16
        for i in range(15):
            y1 = chart_y - int((chart_data[i] - 80) * 2) 
            y2 = chart_y - int((chart_data[i+1] - 80) * 2)
            display.line(i * step, y1, (i+1) * step, y2, 1)
        
        display.invert(1 if danger_mode else 0)
        display.show()
    except OSError:
        pass

# --- Encryption ---
def pad(data):
    pad_len = 16 - (len(data) % 16)
    return data + (chr(pad_len) * pad_len)

def encrypt_data(plain_text):
    iv = b'\x00' * 16 
    cipher = ucryptolib.aes(AES_KEY, 2, iv) 
    padded_text = pad(plain_text)
    encrypted_bytes = cipher.encrypt(padded_text)
    return ubinascii.b2a_base64(encrypted_bytes).decode().strip()

# --- Web Portal (Captive Portal Logic) ---
INDEX_HTML = """
<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  body { background:#121212; color:white; font-family:sans-serif; text-align:center; }
  .card { background:#1e1e1e; padding:20px; border-radius:10px; max-width:350px; margin:auto; }
  input { width:80%; padding:10px; margin:10px 0; background:#2a2a2a; color:white; border:1px solid #333; }
  button { background:#6200ea; color:white; border:none; padding:10px; width:85%; border-radius:5px; }
</style>
<script>
  setInterval(() => {
    fetch('/status').then(r => r.json()).then(d => {
      document.getElementById('w-scr').setAttribute('stroke', d.screen ? '#0f0' : '#f00');
      document.getElementById('w-b1').setAttribute('stroke', d.btn1 ? '#0f0' : '#f00');
      document.getElementById('w-b2').setAttribute('stroke', d.btn2 ? '#0f0' : '#f00');
    });
  }, 2000);
</script>
</head><body>
<div class="card">
  <h2>Device Setup</h2>
  <svg width="200" height="120">
    <rect x="70" y="50" width="60" height="60" fill="#333" />
    <rect x="70" y="5" width="60" height="30" fill="#111" />
    <line id="w-scr" x1="100" y1="35" x2="100" y2="50" stroke="#f00" stroke-width="3"/>
    <circle cx="20" cy="80" r="10" fill="#444" />
    <line id="w-b1" x1="30" y1="80" x2="70" y2="80" stroke="#f00" stroke-width="3"/>
    <circle cx="180" cy="80" r="10" fill="#444" />
    <line id="w-b2" x1="170" y1="80" x2="130" y2="80" stroke="#f00" stroke-width="3"/>
  </svg>
  <form action="/save" method="POST">
    <input name="ssid" placeholder="WiFi SSID"><br>
    <input name="pass" type="password" placeholder="Password"><br>
    <input name="apikey" type="password" placeholder="Activation Key"><br>
    <button type="submit">Connect & Validate</button>
  </form>
</div></body></html>
"""

def generate_error_page(message):
    return f"""HTTP/1.1 200 OK\nContent-Type: text/html\n\n
    <!DOCTYPE html><html><body style="background:#121212;color:white;font-family:sans-serif;text-align:center;padding-top:50px;">
    <h2>Error: {message}</h2>
    <br><br><a href="/" style="color:#0f0;text-decoration:none;font-size:20px;">&#8592; Go Back</a>
    </body></html>"""

def start_portal():
    global in_portal_mode
    in_portal_mode = True
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    ap.config(essid="HealthMon_Setup")
    update_screen("SETUP MODE", "Connect to:", "HealthMon_Setup")
    
    s = socket.socket()
    s.bind(('', 80))
    s.listen(1)
    
    while in_portal_mode:
        cl, addr = s.accept()
        request = cl.recv(1024).decode()
        
        if "GET /status" in request:
            scr = 60 in i2c.scan()
            b1 = btn_new_user.value() == 1 
            b2 = btn_reset.value() == 1
            res = '{"screen":%s,"btn1":%s,"btn2":%s}' % (str(scr).lower(), str(b1).lower(), str(b2).lower())
            cl.send('HTTP/1.1 200 OK\nContent-Type: application/json\n\n' + res)
            
        elif "POST /save" in request:
            try:
                # 1. Parse Credentials
                temp_ssid = request.split("ssid=")[1].split("&")[0]
                temp_pass = request.split("pass=")[1].split("&")[0]
                temp_key = request.split("apikey=")[1].split()[0].strip()
                
                update_screen("TESTING", "Connecting WiFi...")

                # 2. Test WiFi Connection first
                sta = network.WLAN(network.STA_IF)
                sta.active(True)
                sta.connect(temp_ssid, temp_pass)
                
                connected = False
                for _ in range(20): # 10 second timeout
                    if sta.isconnected():
                        connected = True
                        break
                    utime.sleep(0.5)
                
                if not connected:
                    update_screen("ERROR", "WiFi Failed!")
                    cl.send(generate_error_page("WiFi connection failed. Check SSID/Password."))
                    cl.close()
                    continue

                update_screen("TESTING", "Validating Key...")

                # 3. Test API Key against backend
                try:
                    res = urequests.get("https://[domain or ip]/iot/auth?devid=" + mac, headers={"api": temp_key})
                    status = res.status_code
                    
                    if status == 200:
                        # 4. Success -> Save and Reboot
                        auth_data = res.json()
                        config["ssid"] = temp_ssid
                        config["pass"] = temp_pass
                        config["api_key"] = temp_key
                        config["token"] = auth_data.get("access_token", "")
                        save_config()
                        
                        update_screen("SUCCESS", "Key Validated!", "Rebooting...")
                        cl.send('HTTP/1.1 200 OK\n\n<!DOCTYPE html><html><body style="background:#121212;color:#0f0;text-align:center;margin-top:50px;font-family:sans-serif;"><h3>Success! Device is rebooting...</h3></body></html>')
                        cl.close()
                        utime.sleep(2)
                        machine.reset()
                    else:
                        update_screen("ERROR", "Invalid Key!", f"HTTP {status}")
                        cl.send(generate_error_page(f"Invalid Activation Key. Server returned {status} Unauthorized."))
                        cl.close()
                    res.close()
                    
                except Exception as e:
                    update_screen("ERROR", "Server Offline!")
                    cl.send(generate_error_page("Server is offline or unreachable."))
                    cl.close()

            except Exception as e:
                cl.send(generate_error_page("Invalid Form Data submitted."))
                cl.close()
                
        else:
            cl.send('HTTP/1.1 200 OK\n\n' + INDEX_HTML)
        cl.close()

# --- Network Operations ---
def connect_wifi():
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    if not config["ssid"]: return False
    
    update_screen("WIFI", "Connecting...", config["ssid"])
    sta.connect(config["ssid"], config["pass"])
    
    for _ in range(20):
        if sta.isconnected():
            update_screen("CONNECTED", "IP:", sta.ifconfig()[0])
            utime.sleep(2)
            return True
        utime.sleep(0.5)
    return False

def acquire_token():
    global is_authorized, token_acquired_at
    update_screen("NEW PROFILE", "Acquiring...", "Please wait")
    try:
        saved_api_key = config.get("api_key", "")
        res = urequests.get("https://[domain or ip]/iot/auth?devid=" + mac, headers={"api": saved_api_key})
        if res.status_code == 200:
            auth_data = res.json()
            config["token"] = auth_data.get("access_token", "")
            save_config()
            is_authorized = True
            token_acquired_at = utime.time()
            update_screen("SUCCESS", "Profile Created")
        res.close()
    except Exception as e:
        update_screen("ERROR", "Auth Failed", str(e))

def send_vitals():
    global last_transmit
    spo2 = 20 + (utime.ticks_ms() % 20)
    hr = 80 + (utime.ticks_ms() % 15)
    sys = 120
    dia = 82
    
    chart_data.pop(0)
    chart_data.append(spo2)
    
    vitals_data = {
        "device_id": mac, 
        "spo2": spo2,
        "heart_rate": hr,
        "bp_systolic": sys,
        "bp_diastolic": dia
    }
    
    secure_payload = {}
    for key, value in vitals_data.items():
        if key == "device_id":
            secure_payload[key] = value
        else:
            secure_payload[key] = encrypt_data(str(value))
            
    transport_payload = ujson.dumps(secure_payload)
    
    try:
        headers = {
            "Authorization": "Bearer " + config["token"], 
            "Content-Type": "application/json"
        }
        res = urequests.post(
            "https://[domain or ip]/iot/vitals", 
            headers=headers, 
            data=transport_payload
        )
        res.close()
        last_transmit = utime.time()
        
        if utime.time() - token_acquired_at < 600:
            update_vitals_screen(spo2, hr, sys, dia)
    except Exception as e:
        print("Send error:", e)

def fetch_prediction():
    global last_predict, danger_mode, latest_prediction
    try:
        headers = {"Authorization": "Bearer " + config["token"]}
        res = urequests.get("https://[domain or ip]/iot/predict", headers=headers)
        if res.status_code == 200:
            data = res.json()
            
            confidence = data.get('results', {}).get('confidence', 0)
            latest_prediction = str(confidence) + "%"
            
            if confidence > 75:
                danger_mode = True
            else:
                danger_mode = False
                
            draw_chart(confidence)
            
        res.close()
        last_predict = utime.time()
    except:
        pass

# --- Execution ---
load_config()
if not connect_wifi():
    start_portal()

while True:
    if btn_reset.value() == 0:
        update_screen("RESETTING", "Wiping data...")
        import os
        try: os.remove("config.json")
        except: pass
        utime.sleep(2)
        machine.reset()
    
    if btn_new_user.value() == 0:
        acquire_token()
        utime.sleep(1)

    if is_authorized and network.WLAN(network.STA_IF).isconnected():
        now = utime.time()
        
        if now - last_transmit >= 5:
            send_vitals()
            
        if now - token_acquired_at > 60:
            if now - last_predict >= 60:
                fetch_prediction()
                
    utime.sleep_ms(100)
