from flask import Flask, request, jsonify
import smbus2
import RPi.GPIO as GPIO
import time
import math
import threading
import socket
from RPLCD.gpio import CharLCD

app = Flask(__name__)

# I2C 주소 및 버스
MPU6050_ADDR = 0x68
bus = smbus2.SMBus(1)

# GPIO 핀 설정
RED = 17
GREEN = 27
BLUE = 22
BUZZER = 23

# LCD 핀 설정
lcd = CharLCD(
    numbering_mode=GPIO.BCM,
    cols=16, rows=2,
    pin_rs=26,
    pin_e=13,
    pins_data=[5, 6, 19, 21]
)

# GPIO 초기화
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)
GPIO.setup(RED, GPIO.OUT)
GPIO.setup(GREEN, GPIO.OUT)
GPIO.setup(BLUE, GPIO.OUT)
GPIO.setup(BUZZER, GPIO.OUT)

# LED 색상 제어 함수
def set_led(color):
    colors = {
        "red": (1, 0, 0),
        "green": (0, 1, 0),
        "blue": (0, 0, 1),
        "magenta": (1, 0, 1),
        "cyan": (0, 1, 1),
        "off": (0, 0, 0)
    }
    r, g, b = colors.get(color, (0, 0, 0))
    GPIO.output(RED, r)
    GPIO.output(GREEN, g)
    GPIO.output(BLUE, b)

# MPU6050 초기화
def init_MPU6050():
    bus.write_byte_data(MPU6050_ADDR, 0x6B, 0)

# 센서 값 읽기
def read_word_2c(addr):
    high = bus.read_byte_data(MPU6050_ADDR, addr)
    low = bus.read_byte_data(MPU6050_ADDR, addr + 1)
    val = (high << 8) + low
    if val >= 0x8000:
        val = -((65535 - val) + 1)
    return val

def read_accel():
    acc_x = read_word_2c(0x3B) / 16384.0
    acc_y = read_word_2c(0x3D) / 16384.0
    acc_z = read_word_2c(0x3F) / 16384.0
    return acc_x, acc_y, acc_z

# 넘어짐 판단
def is_tipped(acc_x, acc_y, acc_z):
    angle = math.degrees(math.acos(acc_z / math.sqrt(acc_x**2 + acc_y**2 + acc_z**2)))
    return angle > 45

# 상태 변수
gyro_status = "정상"
led_color = "cyan"
returned = False
previous_status = None
parking_status = "확인되지 않음"

# 자이로센서 모니터링
def sensor_loop():
    global gyro_status, led_color, returned, previous_status
    while True:
        if not returned:
            ax, ay, az = read_accel()
            if is_tipped(ax, ay, az):
                gyro_status = "넘어짐"
                led_color = "magenta"
                set_led("magenta")
                if previous_status != "넘어짐":
                    print("⚠️ Scooter tipped!")
                    previous_status = "넘어짐"
                GPIO.output(BUZZER, 1)
                time.sleep(0.3)
                GPIO.output(BUZZER, 0)
                time.sleep(0.3)
            else:
                gyro_status = "정상"
                led_color = "cyan"
                set_led("cyan")
                GPIO.output(BUZZER, 0)
                if previous_status != "정상":
                    print("✅ Scooter upright")
                    previous_status = "정상"
                time.sleep(0.5)

# 주차 메시지 수신 서버
def parking_message_server():
    global parking_status
    HOST = '0.0.0.0'
    PORT = 8888
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((HOST, PORT))
        server.listen(1)
        while True:
            print("⏳ 클라이언트 연결 대기 중...")
            conn, addr = server.accept()
            print(f"✅ 연결됨: {addr}")
            with conn:
                while True:
                    try:
                        data = conn.recv(1024).decode()
                        if not data:
                            print("🔌 연결 종료")
                            break
                        print(f"💬 받은 메시지: {data}")
                        if "주차구역 진입" in data:
                            parking_status = "주차구역 진입완료"
                        elif "비어있음" in data:
                            parking_status = "비어있음"
                        else:
                            parking_status = "주차구역을 확인해주세요"
                        print("🅿️ parking_status =", parking_status)
                    except Exception as e:
                        print("❌ 오류 발생:", e)
                        break

@app.route('/')
def index():
    return "<h2>Flask server is running.</h2>"

@app.route('/status', methods=['GET'])
def status():
    if returned:
        return jsonify(gyro="", led="", parking="")
    else:
        return jsonify(gyro=gyro_status, led=led_color, parking=parking_status)

@app.route('/return', methods=['POST'])
def return_scooter():
    global returned
    print(f"📥 Return 요청 시 상태: gyro={gyro_status}, led={led_color}, parking={parking_status}")
    if gyro_status == "정상" and led_color == "cyan" and parking_status == "주차구역 진입완료":
        returned = True
        set_led("green")
        GPIO.output(BUZZER, 0)
        lcd.clear()
        lcd.write_string("✔ Returned!")
        lcd.cursor_pos = (1, 0)
        lcd.write_string("Thank you :)")
        return jsonify(status="ok", message="반납 완료", gyro=gyro_status, led=led_color)
    else:
        print("❌ 반납 조건 불충족 → 반납 실패")
        return jsonify(status="fail", message="킥보드를 다시 확인해 주세요", gyro=gyro_status, led=led_color)

# 메인 실행
if __name__ == '__main__':
    try:
        init_MPU6050()
        lcd.clear()
        lcd.write_string("Waiting for")
        lcd.cursor_pos = (1, 0)
        lcd.write_string("return...")
        threading.Thread(target=sensor_loop, daemon=True).start()
        threading.Thread(target=parking_message_server, daemon=True).start()
        print("🚀 Flask server started at http://0.0.0.0:5000/")
        app.run(host='0.0.0.0', port=5000)
    except KeyboardInterrupt:
        print("🛑 프로그램 수동 종료됨")
    finally:
        set_led("off")
        GPIO.output(BUZZER, 0)
        lcd.clear()
        lcd.write_string("System stopped")
        GPIO.cleanup()