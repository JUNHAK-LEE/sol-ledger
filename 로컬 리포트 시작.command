#!/bin/zsh
cd "${0:A:h}" || exit 1
echo "읽기 전용 Solana 서버를 시작합니다. 아래 로컬 주소를 웹브라우저에서 여세요."
echo "종료하려면 이 창에서 Control+C를 누르세요."
exec /usr/bin/env python3 server.py
