# Linux / macOS / MSYS2 용 빌드.  make        -> 라이브러리 빌드
#                                make test   -> C 단위 테스트
CC      ?= gcc
CFLAGS  ?= -O2 -Wall -Wextra -std=c99
SRC      = escape.c scenario_data.c

ifeq ($(OS),Windows_NT)
  LIB = escape.dll
else ifeq ($(shell uname -s),Darwin)
  LIB = libescape.dylib
else
  LIB = libescape.so
endif

all: $(LIB)

$(LIB): $(SRC) escape.h scenario_data.h
	$(CC) $(CFLAGS) -shared -fPIC -o $(LIB) $(SRC)

test: $(SRC) tests/test_core.c
	$(CC) $(CFLAGS) -o test_core $(SRC) tests/test_core.c
	./test_core

clean:
	rm -f libescape.so libescape.dylib escape.dll test_core
