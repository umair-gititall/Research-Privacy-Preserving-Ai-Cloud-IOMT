<h1>A Privacy-Preserving Cloud Pipeline Offloading Heavy AI Compute for Temporal Patient Profiling in Data-Gathering IoMT</h1>

<p>This repository contains the local testing interface and hardware setup for a data-gathering Internet of Medical Things (IoMT) edge device and its supporting backend cloud pipeline.</p>

<h2>Hardware Architecture</h2>

<p>The edge device utilizes an ESP32 microcontroller interfaced with an I2C OLED display and two tactile push buttons for user interaction. Below is the circuit schematic for the edge device:</p>

<img src="Images/Circuit.png" alt="ESP32 Circuit Diagram for IoMT Device" width="800"/>

<h3>Pinout Details</h3>
<ul>
  <li><strong>OLED Display (I2C):</strong>
    <ul>
      <li><code>VCC</code> &#8594; ESP32 <code>3V3</code> (Red Wire)</li>
      <li><code>GND</code> &#8594; ESP32 <code>GND</code> (Black Wire)</li>
      <li><code>SCL</code> &#8594; ESP32 <code>GPIO 22</code> (Pink Wire)</li>
      <li><code>SDA</code> &#8594; ESP32 <code>GPIO 21</code> (Green Wire)</li>
    </ul>
  </li>
  <li><strong>Push Buttons:</strong>
    <ul>
      <li><strong>Button 1:</strong> ESP32 <code>GPIO 5</code> (Cyan Wire) & <code>GND</code></li>
      <li><strong>Button 2:</strong> ESP32 <code>GPIO 4</code> (Orange Wire) & <code>GND</code></li>
    </ul>
  </li>
</ul>

<hr>

<h2>Local Testing Interface Initialization</h2>

<p>To replicate this local testing interface, both the backend server and the ESP32 microcontroller environments must be initialized. The following commands detail the setup process for a standard Linux environment.</p>

<h3>1. Backend Setup (FastAPI)</h3>

<p>The backend requires Python 3 and a local MySQL/MariaDB server configured with the credentials specified in the backend script (<code>root:Password</code> on <code>localhost</code> with the database <code>iot_db</code>).</p>

<pre><code class="language-bash"># 1. Create a Python virtual environment to install pip packages 
python3 -m venv venv
source venv/bin/activate

# 2. Install required backend dependencies
pip install fastapi uvicorn sqlalchemy aiomysql cryptography PyJWT numpy pydantic fastapi-users

# 3. Create the database
mariadb -u root -pPassword -e "CREATE DATABASE iot_db;"

# 4. Start the FastAPI endpoint on the server
uvicorn main:app --host 0.0.0.0 --port 80 --reload
</code></pre>

<blockquote>
  <p><strong>Note:</strong> The ESP32 captive portal and routing logic defaults to port 80. Ensure local firewall rules permit this inbound traffic, or adjust the target URL within the ESP32 firmware to match an open port.</p>
</blockquote>

<h3>2. Edge Device Setup (ESP32)</h3>

<p>The edge device requires the MicroPython firmware and command-line utilities to flash the microcontroller and transfer the Python scripts.</p>

<pre><code class="language-bash"># 1. Install esptool to flash files and ampy to transfer files
pip install esptool adafruit-ampy

# 2. Erase the ESP32 and flash the MicroPython firmware (downloaded from https://micropython.org/)
esptool.py --chip esp32 --port /dev/ttyUSB0 erase_flash
esptool.py --chip esp32 --port /dev/ttyUSB0 write_flash -z 0x1000 esp32-xxxx.bin

# 3. Send the edge script to the ESP32 as main.py
ampy --port /dev/ttyUSB0 put your_esp_script.py main.py
</code></pre>

<blockquote>
  <p><strong>Note:</strong> The serial port <code>/dev/ttyUSB0</code> is standard for most Linux distributions; verify your specific hardware mount point before execution.</p>
</blockquote>