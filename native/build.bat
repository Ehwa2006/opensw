@echo off
REM Windows 용 빌드 스크립트 (MSYS2/MinGW 의 gcc 가 PATH 에 있어야 함)
gcc -O2 -Wall -Wextra -std=c99 -shared -o escape.dll escape.c scenario_data.c
if errorlevel 1 (
  echo.
  echo [실패] gcc 를 찾을 수 없거나 컴파일 오류가 났습니다.
  exit /b 1
)
echo [성공] escape.dll 생성 완료
