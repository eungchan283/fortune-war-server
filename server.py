import socketio
import eventlet
import random

# 서버 객체 생성 (누구나 접속할 수 있도록 cors 허용)
sio = socketio.Server(cors_allowed_origins='*')
app = socketio.WSGIApp(sio)

# 생성된 방들을 관리할 딕셔너리
# 구조: { "8327": { "host": sid, "guest": sid, "mode": 1, "guest_ready": False } }
rooms = {}

@sio.event
def connect(sid, environ):
    print(f"[접속] 새로운 사령관 통신망 연결: {sid}")
# 🌟 (추가) 리매치 시 서로의 변경된 승률/계급 정보를 교환해주는 통신망

@sio.event
def refresh_profile(sid, data):
    room_code = data.get('code')
    info = data.get('info')
    if room_code and room_code in rooms:
        # 🌟 (핵심 수정) 서버도 자신의 수첩(메모리)에 최신 프로필을 확실히 덮어씁니다!
        if rooms[room_code]['host'] == sid:
            rooms[room_code]['host_info'] = info
        elif rooms[room_code]['guest'] == sid:
            rooms[room_code]['guest_info'] = info
            
        # 같은 방에 있는 '나를 제외한 상대방'에게 내 최신 프로필을 쏴줍니다!
        sio.emit('profile_refreshed', {'info': info}, room=room_code, skip_sid=sid)
@sio.event
def disconnect(sid):
    print(f"[종료] 통신망 연결 끊김: {sid}")
    
    # 현재 서버에 생성된 모든 방을 돌며 나간 사람(sid)이 있는지 찾습니다.
    for code, room in list(rooms.items()):
        
        # 🌟 케이스 1: 방장이 나간 경우 (방을 완전히 폭파합니다)
        if room['host'] == sid:
            if room['guest']:
                if room.get('status') == 'playing':
                    sio.emit('game_result_by_exit', {"result": "win", "msg": "방장의 통신이 두절되어\n부전승 처리되었습니다!"}, room=room['guest'])
                else:
                    sio.emit('lobby_closed', {"msg": "방장이 대기실을 떠나\n방이 해산되었습니다."}, room=room['guest'])
            
            del rooms[code]
            print(f"[폭파] 방 {code} - 방장 이탈로 방 삭제됨")
            break
            
        # 🌟 케이스 2: 참가자가 나간 경우 (방을 유지하고 참가자 자리만 비웁니다!)
        elif room['guest'] == sid:
            # 1. 방장에게 참가자가 나갔음을 알립니다. (대기실 UI 갱신용)
            sio.emit('guest_left', {"msg": "참가자가 방을 나갔습니다."}, room=room['host'])
            
            # 2. 만약 전투 중이었다면 방장에게 부전승 판결을 내립니다.
            if room.get('status') == 'playing':
                sio.emit('game_result_by_exit', {"result": "win", "msg": "적군(참가자)이 이탈하여\n부전승 처리되었습니다!"}, room=room['host'])
                
            # 3. 방을 폭파하지 않고, 참가자 정보만 깨끗하게 초기화합니다!
            room['guest'] = None
            room['guest_info'] = None
            room['guest_ready'] = False
            room['status'] = 'lobby' # 새로운 참가자를 받기 위해 상태를 대기실로 변경
            print(f"[유지] 방 {code} - 참가자 이탈, 방은 계속 유지됨")
            break

# 1. 방장: 방 만들기 요청
@sio.event
def create_room(sid, data): # 🌟 (수정) 클라이언트가 보내는 data를 받도록 추가!
    # 중복되지 않는 4자리 난수 생성
    while True:
        code = str(random.randint(1000, 9999))
        if code not in rooms:
            break
            
    
    rooms[code] = {
        "host": sid,
        "host_info": data.get('my_info'), 
        "guest": None,
        "guest_info": None,               
        "mode": 1,
        "guest_ready": False,
        "status": "lobby"  # 🌟 (추가) 현재 방 상태를 '대기실'로 기록합니다!
    }
    sio.enter_room(sid, code) # 방장을 소켓 방에 입장시킴
    print(f"[방 생성] 방 번호 {code} (방장: {sid})")
    
    # 방장에게 생성된 4자리 코드를 반환
    return {"success": True, "code": code}


# 2. 참가자: 방 접속 요청
@sio.event
def join_room(sid, data):
    code = str(data.get('code'))
    
    # 방이 존재하고, 아직 참가자가 없다면 입장 성공
    if code in rooms and rooms[code]['guest'] is None:
        rooms[code]['guest'] = sid
        rooms[code]['guest_info'] = data.get('my_info') # 🌟 (추가) 참가자 신상 정보 보관
        
        sio.enter_room(sid, code) # 참가자를 소켓 방에 입장시킴
        print(f"[방 입장] 방 번호 {code}에 참가자 입장 (참가자: {sid})")
        
        # 🌟 1. 방장에게 "참가자가 들어왔다"며 참가자 정보를 통째로 쏴줌!
        sio.emit('guest_joined', {'guest_info': rooms[code]['guest_info']}, room=rooms[code]['host'])
        
        # 🌟 2. 참가자에게 "접속 성공"과 "현재 모드", 그리고 "방장의 정보"를 반환!
        return {
            "success": True, 
            "mode": rooms[code]['mode'],
            "host_info": rooms[code]['host_info'] # 방장 정보 전달
        }
    else:
        return {"success": False, "msg": "방 번호가 틀렸거나 이미 꽉 찬 방입니다."}

# 3. 방장: 모드 변경
@sio.event
def change_mode(sid, data):
    code = data.get('code')
    mode = data.get('mode')
    
    # 요청한 사람이 진짜 방장이 맞는지 확인
    if code in rooms and rooms[code]['host'] == sid:
        rooms[code]['mode'] = mode
        rooms[code]['guest_ready'] = False # 모드가 바뀌면 준비 상태 강제 해제
        print(f"[모드 변경] 방 번호 {code} -> 모드 {mode}로 변경됨")
        
        # 참가자에게 바뀐 모드와 레디 해제 상태를 알림
        sio.emit('room_updated', {"mode": mode, "guest_ready": False}, room=code)

# 4. 참가자: Ready 상태 변경
@sio.event
def toggle_ready(sid, data):
    code = data.get('code')
    is_ready = data.get('is_ready')
    
    # 요청한 사람이 참가자가 맞는지 확인
    if code in rooms and rooms[code]['guest'] == sid:
        rooms[code]['guest_ready'] = is_ready
        print(f"[준비 상태] 방 번호 {code} -> 참가자 Ready: {is_ready}")
        
        # 방장에게 참가자의 레디 상태를 알림
        sio.emit('ready_updated', {"guest_ready": is_ready}, room=rooms[code]['host'])

# 5. 방장: 게임 Start!
@sio.event
def start_game(sid, data):
    code = data.get('code')
    
    if code in rooms and rooms[code]['host'] == sid:
        # 참가자가 레디를 했는지 최종 확인
        if rooms[code]['guest_ready']:
            print(f"[게임 시작] 방 번호 {code} 작전 개시!")
            
            # 🌟 (추가) 게임이 시작되면 방의 상태를 '전투 중'으로 바꿉니다!
            rooms[code]['status'] = "playing" 
            
            # 방 안의 모두(방장, 참가자)에게 게임 시작 신호를 보냄!
            sio.emit('game_started', {"mode": rooms[code]['mode']}, room=code)
            return {"success": True}
        else:
            return {"success": False, "msg": "참가자가 아직 준비되지 않았습니다."}
# 6. 인게임: 참가자 & 방장 카드 제출 및 교환
@sio.event
def submit_placement(sid, data):
    code = data.get('code')
    zones = data.get('zones')
    penalties = data.get('penalties') # 현재 가지고 있는 페널티 정보도 같이 보냄
    
    if code in rooms:
        # 방 정보에 'placements' 보관함이 없으면 만들기
        if 'placements' not in rooms[code]:
            rooms[code]['placements'] = {}
            
        # 보관함에 내 카드와 페널티 저장
        rooms[code]['placements'][sid] = {
            'zones': zones,
            'penalties': penalties
        }
        print(f"[전투] 방 {code} - {sid}님 작전 배치 완료")
        
        # 만약 보관함에 2명의 데이터가 모두 모였다면? -> 양쪽으로 결과를 쏴줌!
        if len(rooms[code]['placements']) == 2:
            print(f"[전투] 방 {code} - 양측 배치 완료! 결과 전송")
            sio.emit('round_result', rooms[code]['placements'], room=code)
            
            # 다음 라운드를 위해 보관함 비우기
            rooms[code]['placements'] = {}
        else:
            # 아직 나 혼자만 제출했다면, 상대방에게 "상대가 배치를 끝냈어!"라고 살짝 알림
            sio.emit('opponent_submitted', room=code, skip_sid=sid)
# [server.py 맨 아래 if __name__ == '__main__': 부분을 이렇게 바꿔주세요]
# 7. 인게임: 항복 선언
@sio.event
def surrender(sid, data):
    code = data.get('code')
    if code in rooms:
        # 상대방(남아있는 사령관)의 ID를 찾습니다.
        opponent_sid = rooms[code]['guest'] if rooms[code]['host'] == sid else rooms[code]['host']
        
        if opponent_sid:
            # 📢 상대방에게 찰진 항복 승리 메시지 전송!
            sio.emit('game_result_by_exit', {
                "result": "win",
                "msg": "적군이 백기를 들었습니다!\n항복을 받아내어 승리했습니다!"
            }, room=opponent_sid)
        
        # 🌟 (핵심) 이미 항복으로 승패가 났으니, 뒤이어 연결이 끊기더라도 '통신 두절' 메시지가 또 가지 않도록 방 상태를 바꿉니다.
        rooms[code]['status'] = 'surrendered'
if __name__ == '__main__':
    import os
    # 클라우드 서비스가 제공하는 포트 번호를 사용하고, 없으면 5000번을 씁니다.
    port = int(os.environ.get("PORT", 5000))
    
    print("=======================================")
    print(f"Fortune War 중앙 통신 서버 가동 시작...")
    print(f"포트 {port}번에서 대기 중입니다.")
    print("=======================================")
    
    # 0.0.0.0으로 열어야 외부 접속을 받아들일 수 있습니다.
    eventlet.wsgi.server(eventlet.listen(('0.0.0.0', port)), app)
