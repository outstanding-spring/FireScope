"""Run the local monitoring worker independently of the dashboard."""

import time
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from alerts import ROOT, heartbeat, poll_region, watches


def main():
    load_dotenv(ROOT / ".env")
    print("FireScope 감시 작업 시작. 대시보드에서 관심 지역을 활성화하세요.", flush=True)
    try:
        while True:
            heartbeat()
            for region, watch in watches().items():
                if not watch["enabled"]:
                    continue
                heartbeat()
                result = poll_region(region)
                if result is None:
                    continue
                stamp = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M")
                if "error" in result:
                    print(f"{stamp} {result['region']} · {result['error']}", flush=True)
                elif result["baseline"]:
                    print(f"{stamp} {result['region']} · 초기 관측 기준 저장", flush=True)
                elif result["new_events"]:
                    print(f"{stamp} {result['region']} · 확인 필요 관측 {result['new_events']}건", flush=True)
            time.sleep(60)
    except KeyboardInterrupt:
        print("FireScope 감시 작업 종료.", flush=True)


if __name__ == "__main__":
    main()
