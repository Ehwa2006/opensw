#!/usr/bin/env python3
"""개발용 가짜 랭킹 서버. Godot 담당이 혼자 클라이언트를 시험할 때 쓴다.

예전에는 메모리에만 저장하는 별도 구현이었지만, 실제 서버와 동작이 어긋나는 문제가 있어서
이제는 실제 서버(app/main.py)를 그대로 띄우고 아래만 바꾼다.

- DB: 임시 파일 (끄면 기록이 사라진다)
- 최소 클리어 시간 0초, 배터리 상한 100% (빠른 테스트 플레이도 기록되도록)
- Socket.IO run:event를 보낸 사람에게도 run:news를 돌려준다 (혼자서 받는 쪽 UI도 확인)
- --chatter N: N초마다 가짜 '다른 조종사' 소식을 보낸다 (0이면 끔)

    cd server && pip install -r requirements.txt
    python tools/mock_server.py --port 8000 --chatter 15
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--chatter", type=float, default=0.0, help="가짜 소식 간격(초), 0이면 끔")
    args = ap.parse_args()

    tmp = tempfile.TemporaryDirectory(prefix="lost_signal_mock_")
    # app.db는 import될 때 환경변수를 읽으므로 import보다 먼저 설정한다
    os.environ["LOST_SIGNAL_DB"] = str(Path(tmp.name) / "mock.db")
    os.environ.setdefault("LOST_SIGNAL_MIN_WIN_SEC", "0")
    os.environ.setdefault("LOST_SIGNAL_MAX_WIN_BATTERY", "100")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    import uvicorn
    from app.main import create_app

    print(f"[mock] 임시 DB {os.environ['LOST_SIGNAL_DB']}  http://{args.host}:{args.port}")
    try:
        uvicorn.run(create_app(echo_to_sender=True, chatter_sec=args.chatter),
                    host=args.host, port=args.port, log_level="warning")
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    main()
