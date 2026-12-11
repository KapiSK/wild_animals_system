/*
 * KD_edge_cam: analog PIR production-controller candidate
 * Target: PIC16LF18313, XC8, VDD=3.3V, HFINTOSC=1MHz
 * Based on KD_edge_cam/pic/main.c (PIC12F629).
 * Existing schematic: RA0=U4 EN, RA1=DONE, RA2=PIR,
 * RA4=PIC signal, RA5=LED. RA3=MCLR (10k pull-up recommended).
 * No UART or remote configuration.
 */
#include <xc.h>
#include <stdint.h>

#pragma config FEXTOSC = OFF
#pragma config RSTOSC = HFINT1
#pragma config CLKOUTEN = OFF
#pragma config WDTE = ON
#pragma config PWRTE = ON
#pragma config MCLRE = ON
#pragma config LVP = ON
#pragma config BOREN = ON
#pragma config BORV = HIGH
#pragma config LPBOREN = OFF
#pragma config STVREN = ON
#pragma config CP = OFF
#pragma config CPD = OFF

#define _XTAL_FREQ 1000000UL

/* Calibration: VDD is also the ADC reference. */
#define ADC_VDD_MV         3300UL
#define PIR_CENTER_MV      1100UL
#define PIR_THRESHOLD_MV    550UL
#define PIR_WARMUP_SECONDS   35U
#define TIMEOUT_MAX_COUNT  1800U
#define INTERVAL_WDT_CYCLES 105U
/* Timer0 runs from nominal 31 kHz LFINTOSC with a 1:16384 prescaler. */
#define HEARTBEAT_TICKS ((uint16_t)((6UL * 3600UL * 31000UL + 8192UL) / 16384UL))

/* WDT prescale codes: nominal 8ms and 2s. */
#define WDT_MONITOR_PS       3U
#define WDT_LONG_PS         11U

#if PIR_THRESHOLD_MV == 0 || PIR_CENTER_MV <= PIR_THRESHOLD_MV
#error Invalid PIR lower threshold
#endif
#if PIR_CENTER_MV + PIR_THRESHOLD_MV >= ADC_VDD_MV
#error Invalid PIR upper threshold
#endif

#define ADC_COUNTS(mv) (((mv) * 1023UL + ADC_VDD_MV / 2UL) / ADC_VDD_MV)
#define PIR_LOW_COUNTS  ADC_COUNTS(PIR_CENTER_MV - PIR_THRESHOLD_MV)
#define PIR_HIGH_COUNTS ADC_COUNTS(PIR_CENTER_MV + PIR_THRESHOLD_MV)

#define POWER_EN LATAbits.LATA0
#define DONE_IN  PORTAbits.RA1
#define PIC_SIG  LATAbits.LATA4
#define LED      LATAbits.LATA5

static void set_wdt(uint8_t ps)
{
    CLRWDT();
    /* WDTE=ON: SWDTEN is ignored. WDTPS occupies bits 5:1. */
    WDTCON = (uint8_t)(ps << 1);
    CLRWDT();
}

static void sleep_tick(void)
{
    CLRWDT();
    SLEEP();
    NOP();
    CLRWDT();
}

/* Use only with WDT_LONG_PS selected. */
static void wait_ms(uint16_t ms)
{
    while (ms--) {
        __delay_ms(1);
        CLRWDT();
    }
}

static void blink(uint8_t count, uint16_t ms)
{
    while (count--) {
        LED = 1;
        wait_ms(ms);
        LED = 0;
        wait_ms(ms);
    }
}

static uint16_t read_pir(void)
{
    uint16_t value;
    /* CHS=ANA2, ADC off initially. Enable for one conversion. */
    ADCON0 = 0x09;
    __delay_us(50);
    ADCON0 |= 0x02;             /* GO/DONE = 1 */
    while (ADCON0 & 0x02) {
        /* Let the watchdog reset the controller if conversion stalls. */
    }
    value = ((uint16_t)ADRESH << 8) | ADRESL;
    ADCON0 = 0x08;              /* ADC off before sleep */
    return value;
}

static uint8_t outside(uint16_t sample)
{
    return (sample <= PIR_LOW_COUNTS || sample >= PIR_HIGH_COUNTS);
}

static void restart_heartbeat_timer(void)
{
    T0CON0 = 0x10;              /* Stop Timer0 in 16-bit mode. */
    TMR0H = 0;
    TMR0L = 0;                  /* Writing low commits both bytes. */
    T0CON0 = 0x90;              /* Enabled, 16-bit, 1:1 postscaler. */
}

static void camera_cycle(void)
{
    uint16_t count;
    set_wdt(WDT_LONG_PS);

    /* RA1 is always input; existing R6 provides its 10k pull-down.
     * Do not drive RA1 LOW against ESP32's DONE output at shutdown.
     */
    POWER_EN = 1;
    /* GPIO5 is unused in both uploaded camera sketches.
     * Delay RA4 HIGH until the switched supply has had time to rise.
     */
    blink(15, 100);              /* Approx. 3s boot guard */
    PIC_SIG = 1;
    LED = 1;

    for (count = 0; count < TIMEOUT_MAX_COUNT; count++) {
        if (DONE_IN)
            break;
        wait_ms(100);
        if ((count + 1U) % 5U == 0U)
            LED ^= 1;
    }

    PIC_SIG = 0;                 /* Drop signal before switched power. */
    POWER_EN = 0;
    restart_heartbeat_timer();   /* Cooldown counts toward the next six hours. */
    LED = 0;

    /* Match the old nominal 210s cooldown, not its WDT count. */
    for (count = 0; count < INTERVAL_WDT_CYCLES; count++) {
        if ((count & 1U) == 0U) {
            LED = 1;
            wait_ms(10);
            LED = 0;
        }
        sleep_tick();
    }
    set_wdt(WDT_MONITOR_PS);
}

void main(void)
{
    uint8_t i;
    uint8_t pir_armed = 0;

    INTCON = 0;
    LATA = 0;
    ANSELA = 0x04;              /* RA2 alone is analog. */
    TRISA = 0x0e;               /* RA1, RA2, RA3 input. */
    WPUA = 0;
    CM1CON0 = 0;
    ADCON0 = 0x08;              /* ANA2, ADON=0. */
    ADCON1 = 0x80;              /* Right-justified, Fosc/2, VDD/VSS. */

    T0CON1 = 0x9e;              /* LFINTOSC, asynchronous in Sleep, 1:16384. */
    restart_heartbeat_timer();
    set_wdt(WDT_LONG_PS);
    blink(3, 200);
    /* 35s warm-up. No camera activation during this time. */
    for (i = 0; i < PIR_WARMUP_SECONDS; i++) {
        LED = 1;
        wait_ms(50);
        LED = 0;
        wait_ms(950);
    }

    set_wdt(WDT_MONITOR_PS);
    for (;;) {
        uint8_t low = TMR0L;    /* Reading low latches high, even at rollover. */
        uint16_t now = ((uint16_t)TMR0H << 8) | low;
        uint8_t due = now >= HEARTBEAT_TICKS;
        uint8_t motion = outside(read_pir());

        if (due || (pir_armed && motion)) {
            pir_armed = 0;
            camera_cycle();
        } else {
            if (!motion)
                pir_armed = 1;
            sleep_tick();
        }
    }
}
