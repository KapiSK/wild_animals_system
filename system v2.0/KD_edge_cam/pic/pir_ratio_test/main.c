/*
 * PIC12F629 + PaPIRs: HIGH時間割合による単体判定テスト。
 * 本番pic/main.cとは別にビルドする。ESP32への給電は行わない。
 * GP2=PIR、GP4=観測窓、GP5=LED、GP0=MOSFET（常にLOW）。
 * 内部4MHz、Timer1 1:1（1tick=1us）。割り込みサービスルーチンは使わない。
 */
#include <xc.h>
#include <stdint.h>

#pragma config FOSC = INTRCIO
#pragma config WDTE = ON
#pragma config PWRTE = ON
#pragma config MCLRE = OFF
#pragma config BOREN = OFF
#pragma config CP = OFF
#pragma config CPD = OFF

#define _XTAL_FREQ 4000000UL
#ifndef PIR_THRESHOLD_PERCENT
#define PIR_THRESHOLD_PERCENT 10UL
#endif
#ifndef PIR_WINDOW_MS
#define PIR_WINDOW_MS 3000UL
#endif
#ifndef PIR_SAMPLE_US
#define PIR_SAMPLE_US 500UL
#endif
#ifndef PIR_WARMUP_SECONDS
#define PIR_WARMUP_SECONDS 30
#endif

#define SAMPLE_COUNT (PIR_WINDOW_MS * 1000UL / PIR_SAMPLE_US)
#define REQUIRED_HIGH ((SAMPLE_COUNT * PIR_THRESHOLD_PERCENT + 99UL) / 100UL)
#if PIR_THRESHOLD_PERCENT < 1 || PIR_THRESHOLD_PERCENT > 100
#error "PIR_THRESHOLD_PERCENT must be 1..100"
#endif
#if PIR_SAMPLE_US < 500 || PIR_SAMPLE_US > 10000
#error "PIR_SAMPLE_US must be 500..10000"
#endif
#if PIR_WINDOW_MS < 1 || PIR_WINDOW_MS > 10000
#error "PIR_WINDOW_MS must be 1..10000"
#endif
#if PIR_WARMUP_SECONDS < 0 || PIR_WARMUP_SECONDS > 255
#error "PIR_WARMUP_SECONDS must be 0..255"
#endif
#if (PIR_WINDOW_MS * 1000UL) % PIR_SAMPLE_US != 0
#error "Window must contain a whole number of samples"
#endif
#if SAMPLE_COUNT < 1 || SAMPLE_COUNT > 65535UL
#error "Sample count does not fit uint16_t"
#endif

/* デバッガ確認用。割合の除算を避け、HIGH回数と必要回数を比較する。 */
volatile uint16_t high_count;
volatile uint16_t sample_count;
volatile uint8_t timing_overrun;

static void wait_ms(uint16_t duration) {
    while (duration--) {
        __delay_ms(1);
        CLRWDT();
    }
}

static void blink(uint8_t count, uint16_t on_ms) {
    while (count--) {
        GPIO = 0x20; /* GP5のみHIGH。GP0を含め他の出力はLOW。 */
        wait_ms(on_ms);
        GPIO = 0;
        wait_ms(200);
    }
}

/* 8bitずつの読み取り中に桁上がりした場合は読み直す。 */
static uint16_t timer_now(void) {
    uint8_t hi, lo;
    do {
        hi = TMR1H;
        lo = TMR1L;
    } while (hi != TMR1H);
    return ((uint16_t)hi << 8) | lo;
}

static void observe(void) {
    uint16_t deadline = (uint16_t)PIR_SAMPLE_US;
    uint16_t now;
    high_count = 0;
    sample_count = 0;
    timing_overrun = 0;
    T1CON = 0;
    TMR1H = 0;
    TMR1L = 0;
    PIR1bits.TMR1IF = 0;
    GPIO = 0x10; /* GP4=観測開始。LEDは消灯。 */
    T1CON = 0x01; /* 内部Fosc/4、1:1、ゲートなし。 */

    while (sample_count < SAMPLE_COUNT) {
        /* Timer1を再ロードせず、絶対期限を進めて処理時間の累積を防ぐ。
         * 符号付き差分で16bitの周回を扱う。各期限の間隔は32768us未満。
         */
        do {
            now = timer_now();
            CLRWDT();
        } while ((int16_t)(now - deadline) < 0);
        if ((uint16_t)(now - deadline) >= PIR_SAMPLE_US) {
            timing_overrun = 1; /* 周期を落とした観測は採否判定に使用しない。 */
            break;
        }
        if (GP2) high_count++;
        sample_count++;
        deadline += (uint16_t)PIR_SAMPLE_US;
    }
    T1CON = 0;
    GPIO = 0; /* GP4=観測終了。 */
}

void main(void) {
    uint8_t second;
    CMCON = 0x07;
    INTCON = 0;
    PIE1 = 0;
    GPIO = 0;
    TRISIO = 0x0e; /* GP1/GP2/GP3入力、GP0/GP4/GP5出力。 */
    WPU = 0;
    IOC = 0;
    OPTION_REG = 0xcf; /* pull-up無効、INT立上り、WDT 1:128。 */
    T1CON = 0;
    blink(3, 200);
    for (second = 0; second < PIR_WARMUP_SECONDS; second++) wait_ms(1000);

    while (1) {
        GPIO = 0;
        /* 起動時HIGHや採否表示中の検知は受け付けない。
         * LOWを一度観測してから、次の立上りで新しい観測を開始する。
         * HIGH復帰待ちは1msポーリング（スリープではない）。
         */
        INTE = 0;
        while (GP2) wait_ms(1);
        INTF = 0;
        INTE = 1;
        /* LOW確認〜INT有効化の間にHIGHになった場合も拾う。 */
        while (!GP2 && !INTF) {
            CLRWDT();
            SLEEP();
            NOP();
        }
        INTE = 0;
        observe();
        if (timing_overrun) blink(5, 100);
        else if (high_count >= REQUIRED_HIGH) blink(1, 1000);
        else blink(2, 100);
    }
}
