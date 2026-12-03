/*
 * patron.c — accesos al heap con un patrón conocido, para comprobar de extremo
 * a extremo lo que pinta heapmon.
 *
 *   cc -O0 -g -rdynamic -o patron patron.c
 *   ./heapmon.py --retention 5 -- ./patron MODO [MB]
 *
 * -O0 y -rdynamic son necesarios: el shim nombra el sitio de reserva con
 * backtrace()+dladdr(), y así cada modo sale en el treemap con el nombre de su
 * función (reserva_cuarto, reserva_pares...) en vez de "patron+0x1234".
 *
 * Cada modo imprime el resultado ESPERADO en sectores de una página, que es
 * el --sector-size por defecto de heapmon. El sector 0 de un objeto es la
 * página donde empieza.
 *
 * Las páginas enormes transparentes (THP) se desactivan para que el kernel
 * marque página a página; con PATRON_THP=1 se dejan como estén en el sistema.
 */
#define _GNU_SOURCE
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <unistd.h>

static size_t P;      /* tamaño de página */
static size_t TAM;    /* tamaño del objeto grande, en bytes */

/* Una función de reserva por modo: cada una es un "sitio" distinto en el treemap.
 * Ni estas ni las modo_* son static, para que dladdr() encuentre su nombre. */
#define RESERVA(nombre)                                         \
    __attribute__((noinline)) void *nombre(size_t n) {          \
        void *p = malloc(n);                                    \
        if (!p) { perror("malloc"); exit(1); }                  \
        return p;                                               \
    }
RESERVA(reserva_cuarto)
RESERVA(reserva_pares)
RESERVA(reserva_barrido)
RESERVA(reserva_lectura)
RESERVA(reserva_tocado_una_vez)
RESERVA(reserva_nunca_tocado)
RESERVA(reserva_vecinos)
RESERVA(reserva_libera)
RESERVA(reserva_fork)
RESERVA(reserva_superviviente)

static void pausa_ms(int ms) { usleep((useconds_t)ms * 1000); }

static size_t sectores(const void *p, size_t n) {
    uintptr_t a = (uintptr_t)p;
    return (a + n - 1) / P - a / P + 1;
}

static void objeto(const char *nombre, const void *p, size_t n) {
    printf("  objeto %-22s 0x%lx  %zu bytes  %zu sectores\n",
           nombre, (unsigned long)(uintptr_t)p, n, sectores(p, n));
}

/* ---- escribe en bucle solo el primer cuarto ---------------------------- */
void modo_cuarto(void) {
    char *b = reserva_cuarto(TAM);
    objeto("reserva_cuarto", b, TAM);
    printf("ESPERADO: escrituras fijas en los sectores 0..%zu; del %zu en adelante, apagado siempre.\n",
           sectores(b, TAM / 4) - 1, sectores(b, TAM / 4));
    for (;;) { memset(b, 1, TAM / 4); pausa_ms(100); }
}

/* ---- escribe un byte en cada página par -------------------------------- */
void modo_pares(void) {
    char *b = reserva_pares(TAM);
    objeto("reserva_pares", b, TAM);
    puts("ESPERADO: escrituras en los sectores pares (0, 2, 4...) y los impares apagados: rayas alternas.\n"
         "          (El último sector solo contiene los 16 bytes finales y queda apagado.)\n"
         "          Con --sector-size 8K o mayor debe verse todo encendido.");
    for (;;) {
        for (size_t off = 0; off < TAM; off += 2 * P) b[off] = 1;
        pausa_ms(100);
    }
}

/* ---- ventana de escritura que recorre el objeto ------------------------ */
void modo_barrido(void) {
    char *b = reserva_barrido(TAM);
    size_t ventana = TAM / 32;
    objeto("reserva_barrido", b, TAM);
    printf("ESPERADO: una banda de %zu sectores que avanza cada 0,5 s del principio al final (16 s por vuelta)\n"
           "          y deja una estela que se apaga. Con --max-pages menor que el objeto, la banda\n"
           "          desaparece al pasar del límite y reaparece al empezar la vuelta siguiente.\n",
           ventana / P);
    for (size_t pos = 0;; pos = (pos + ventana) % (ventana * 32)) {
        memset(b + pos, 1, ventana);
        pausa_ms(500);
    }
}

/* ---- solo lee (hace falta root + page_idle para verlo) ----------------- */
void modo_lectura(void) {
    char *b = reserva_lectura(TAM);
    volatile unsigned long suma = 0;
    objeto("reserva_lectura", b, TAM);
    memset(b, 1, TAM);      /* hay que escribir una vez para que las páginas existan */
    printf("ESPERADO: como mucho un destello inicial de escritura en todo el objeto. Después:\n"
           "          como root con page_idle, LECTURAS en los sectores 0..%zu y el resto apagado;\n"
           "          sin root, todo apagado (heapmon avisa de que solo ve escrituras).\n",
           sectores(b, TAM / 2) - 1);
    for (;;) {
        for (size_t off = 0; off < TAM / 2; off += P) suma += (unsigned char)b[off];
        pausa_ms(100);
    }
}

/* ---- un objeto escrito una sola vez y otro que nunca se toca ----------- */
void modo_quieto(void) {
    char *a = reserva_tocado_una_vez(TAM);
    char *b = reserva_nunca_tocado(TAM);
    objeto("reserva_tocado_una_vez", a, TAM);
    objeto("reserva_nunca_tocado", b, TAM);
    puts("ESPERADO: los dos objetos aparecen en el treemap. A los 2 s, reserva_tocado_una_vez se enciende\n"
         "          entero UNA vez y se apaga en --retention segundos. reserva_nunca_tocado no se enciende nunca.");
    pausa_ms(2000);
    memset(a, 1, TAM);
    puts("  (escritura única hecha)");
    for (;;) pause();
}

/* ---- objetos pequeños que comparten página ----------------------------- */
void modo_vecinos(void) {
    enum { N = 12, TAMV = 1024 };
    char *v[N];
    for (int i = 0; i < N; i++) v[i] = reserva_vecinos(TAMV);
    uintptr_t p0 = (uintptr_t)v[0] / P, p1 = ((uintptr_t)v[0] + TAMV - 1) / P;
    printf("Solo se escribe en 0x%lx. Por objeto:\n", (unsigned long)(uintptr_t)v[0]);
    for (int i = 0; i < N; i++) {
        uintptr_t q0 = (uintptr_t)v[i] / P, q1 = ((uintptr_t)v[i] + TAMV - 1) / P;
        int comparte = q0 <= p1 && q1 >= p0;
        printf("  0x%lx  %s\n", (unsigned long)(uintptr_t)v[i],
               i == 0 ? "ENCENDIDO (el escrito)"
               : comparte ? "ENCENDIDO (falso positivo: comparte página con el escrito)"
               : "apagado");
    }
    puts("ESPERADO: exactamente lo de la lista (objetos de 1024 bytes, sitio reserva_vecinos).");
    for (;;) { memset(v[0], 1, TAMV); pausa_ms(100); }
}

/* ---- objeto que crece con realloc -------------------------------------- */
void modo_crece(void) {
    size_t paso = 1 << 20, n = 0;
    char *b = NULL;
    printf("ESPERADO: un objeto (sitio modo_crece) que crece 1 MB cada 2 s hasta %zu MB y vuelve a empezar.\n"
           "          Solo debe quedar encendido el último MB (unos %zu sectores al final). Si realloc lo mueve,\n"
           "          cambia la dirección de la etiqueta pero es el mismo recuadro: conserva su sitio en el\n"
           "          treemap y, si está seleccionado, su historial.\n",
           TAM >> 20, paso / P);
    for (;;) {
        if (n + paso > TAM) { free(b); b = NULL; n = 0; }
        n += paso;
        b = realloc(b, n);
        if (!b) { perror("realloc"); exit(1); }
        printf("  ahora 0x%lx  %zu MB\n", (unsigned long)(uintptr_t)b, n >> 20);
        for (int i = 0; i < 20; i++) { memset(b + n - paso, 1, paso); pausa_ms(100); }
    }
}

/* ---- bloques que se van liberando -------------------------------------- */
void modo_libera(void) {
    enum { N = 8 };
    char *v[N];
    size_t tb = TAM / N;
    printf("ESPERADO: %d objetos de %zu MB (sitio reserva_libera), todos encendidos enteros. Cada 3 s se libera\n"
           "          uno y debe desaparecer del treemap en ~1 s. Cuando no queda ninguno, vuelven los %d.\n",
           N, tb >> 20, N);
    for (;;) {
        for (int i = 0; i < N; i++) v[i] = reserva_libera(tb);
        for (int vivos = N; vivos > 0; vivos--) {
            for (int t = 0; t < 30; t++) {
                for (int i = 0; i < vivos; i++)
                    for (size_t off = 0; off < tb; off += P) v[i][off] = 1;
                pausa_ms(100);
            }
            free(v[vivos - 1]);
            printf("  liberado 0x%lx, quedan %d\n", (unsigned long)(uintptr_t)v[vivos - 1], vivos - 1);
        }
    }
}

/* ---- el que escribe es un proceso hijo --------------------------------- */
void modo_fork(void) {
    char *b = reserva_fork(TAM);
    objeto("reserva_fork", b, TAM);
    puts("ESPERADO: el objeto aparece (lo reservó el padre) pero NUNCA se enciende: quien escribe es el hijo,\n"
         "          que tiene su propia copia de la memoria. Es la limitación documentada de un solo proceso.");
    pid_t h = fork();
    if (h < 0) { perror("fork"); exit(1); }
    if (h == 0) {
        prctl(PR_SET_PDEATHSIG, SIGTERM);     /* no sobrevivir al padre */
        for (;;) { memset(b, 1, TAM / 4); pausa_ms(100); }
    }
    printf("  padre %d inactivo, hijo %d escribiendo\n", (int)getpid(), (int)h);
    waitpid(h, NULL, 0);
}

/* ---- realloc que falla: el objeto sigue vivo --------------------------- */
void modo_realloc_falla(void) {
    char *b = reserva_superviviente(TAM);
    volatile size_t enorme = SIZE_MAX - 4096;
    objeto("reserva_superviviente", b, TAM);
    puts("ESPERADO: el objeto sigue en el treemap y encendido entero todo el tiempo.\n"
         "FALLO: si a los 3 s desaparece, el shim lo dio por liberado sin esperar a saber que realloc\n"
         "       había fallado (el shim nuevo avisa con 'r' y repone el objeto con 'U').");
    for (int i = 0; i < 30; i++) { memset(b, 1, TAM); pausa_ms(100); }
    char *volatile vivo = b;      /* si realloc falla, el bloque original sigue siendo válido */
    char *q = realloc(b, enorme);
    if (q) { puts("  (inesperado: el realloc no falló; esta prueba no vale en este sistema)"); vivo = q; }
    printf("  realloc imposible devolvió %p; se sigue escribiendo en 0x%lx\n", (void *)q, (unsigned long)(uintptr_t)vivo);
    for (;;) { memset(vivo, 1, TAM); pausa_ms(100); }
}

static const struct { const char *nombre; void (*f)(void); const char *ayuda; } MODOS[] = {
    {"cuarto",        modo_cuarto,        "escribe en bucle solo el primer 25 % de un objeto"},
    {"pares",         modo_pares,         "escribe un byte en cada página par"},
    {"barrido",       modo_barrido,       "ventana de escritura que recorre el objeto"},
    {"lectura",       modo_lectura,       "solo lee la primera mitad (root + page_idle)"},
    {"quieto",        modo_quieto,        "un objeto escrito una vez y otro nunca tocado"},
    {"vecinos",       modo_vecinos,       "12 objetos de 1 KiB; se escribe en uno solo"},
    {"crece",         modo_crece,         "objeto que crece con realloc; solo se escribe la cola"},
    {"libera",        modo_libera,        "8 bloques activos que se liberan de uno en uno"},
    {"fork",          modo_fork,          "el que escribe es un proceso hijo"},
    {"realloc-falla", modo_realloc_falla, "realloc imposible sobre un objeto que sigue en uso"},
};
enum { NMODOS = sizeof MODOS / sizeof MODOS[0] };

int main(int argc, char **argv) {
    static char salida[4096];     /* búfer estático: que stdio no reserve en el heap */
    setvbuf(stdout, salida, _IOLBF, sizeof salida);
    P = (size_t)sysconf(_SC_PAGESIZE);
    long mb = argc > 2 ? atol(argv[2]) : 64;
    if (argc < 2 || mb < 8) {
        fprintf(stderr, "uso: %s MODO [MB]      (MB >= 8, por defecto 64)\n\nmodos:\n", argv[0]);
        for (int i = 0; i < NMODOS; i++) fprintf(stderr, "  %-14s %s\n", MODOS[i].nombre, MODOS[i].ayuda);
        return 2;
    }
    TAM = (size_t)mb << 20;
    if (!getenv("PATRON_THP")) prctl(PR_SET_THP_DISABLE, 1, 0, 0, 0);
    for (int i = 0; i < NMODOS; i++)
        if (!strcmp(argv[1], MODOS[i].nombre)) {
            printf("patron: modo %s, pid %d, página de %zu bytes, objeto grande de %ld MB\n",
                   MODOS[i].nombre, (int)getpid(), P, mb);
            MODOS[i].f();
            return 0;
        }
    fprintf(stderr, "%s: modo desconocido '%s'\n", argv[0], argv[1]);
    return 2;
}
