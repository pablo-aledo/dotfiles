#!/usr/bin/env python3
r"""
jeveration_composer.py — Composición multi-rol EN UN PASO por compás, ADAPTACIÓN de
la receta de Jeveration al dominio musical (MIDI → MIDI, requiere PyTorch).
NO es una reproducción del paper: ver «Diferencias respecto al paper».
Sustituye la difusión de diffusion_composer.py v4 por generación de un solo
forward sobre códigos discretos; mantiene sus subcomandos, su formato de datos
y la mayor parte de sus opciones. Este fichero unifica las antiguas v1 y v2.

────────────────────────────────────────────────────────────────────────────
Historial (la antigua v1 queda absorbida; --contrast-weight 0 reproduce su pérdida)
────────────────────────────────────────────────────────────────────────────
  • Nuevo: --theta-train adapter. Aproxima la estructura del paper (backbone
    congelado + adaptadores): en la fase decision solo se entrena la entrada
    ξ y las cabezas de θ; el tronco transformer queda congelado en φ.
  • Fase masked: pérdida contrastiva (InfoNCE) sobre z_style. Dos fragmentos
    sin solapamiento de la misma obra se acercan; los de otras obras se alejan.
    El mejor modelo se sigue eligiendo por la CE. --contrast-weight 0 la anula.
  • Validación separada por fichero en las tres fases (antes, por ventanas
    solapadas). Las métricas de val no son comparables con las de la v1.
  • inspect --what style: recuperación por obra frente a una línea base.
  • Misma arquitectura y mismos .npz. Para reutilizar un tokenizador de la v1,
    copia model_config.json y tokenizer_best.pt a un --model-dir NUEVO y
    entrena --phase masked y después --phase decision.

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Jeveration (Liu, Li, Zhang, Wang; arXiv 2611.24738, nov. 2026) genera una
imagen como una única decisión conjunta sobre códigos discretos, sin muestreo
secuencial, a partir de un VLM congelado (Qwen3.5-4B) y un estado aleatorio
compartido ξ. Aquí se adapta la receta; la «imagen» es el piano roll
multi-rol de UN compás:

  1. Tokenizador VQ (fase «tokenizer»). Una red convolucional convierte el
     compás (roles × ticks × pitch) en N códigos de un codebook (por defecto
     celdas de 4 ticks × 8 semitonos) y lo reconstruye con BCE ponderada.
  2. Modelo enmascarado φ (fase «masked»). Un transformer, estilo MaskGIT,
     predice los códigos ocultos de un compás dado el resto, el contexto (los
     códigos de los compases anteriores), la tensión, los roles y el estilo.
  3. Generador de un paso θ (fase «decision»). Parte de los pesos de φ y recibe
     un estado aleatorio COMPARTIDO ξ (cada posición, con prob. ρ=0.6, enmascarada
     o con un código al azar, más ruido σ=0.1). En un único forward decide los N
     códigos a la vez; ξ es lo que coordina las posiciones para que encajen
     (sin él, la selección independiente produce compases incoherentes).
     Se entrena por distribution matching (Di[M]O): se re-enmascara una muestra
     de θ y se empuja θ con sg(p_ψ − p_φ)ᵀ·logits, donde φ congelado es la
     distribución objetivo y ψ, un auxiliar que sigue a θ, su estado actual. En
     el último tramo se añade la corrección guiada por confianza: φ completa
     el 50 % de posiciones menos seguras de la muestra y θ se entrena a
     predecirlas.
  Inferencia: 1 forward de θ por compás (todos los códigos en paralelo) + el
  decoder del tokenizador. El contexto de cada compás son los códigos de los C
  anteriores, que se realimentan directamente.

Diferencias respecto al paper (leer antes de citar este código como «Jeveration»):
  • Falta el VLM congelado, que aporta el prior semántico preentrenado. No hay
    un equivalente musical, así que θ, φ y ψ son transformers pequeños entrenados
    desde cero con el mismo corpus (--d-model, --layers, --heads).
  • Por tanto la coordinación entre posiciones NO viene de un prior externo:
    viene de ξ (que sí es el mecanismo del paper) y de destilar φ (un MaskGIT
    propio) en θ. Es destilación de un modelo enmascarado a un paso, no
    reutilización de conocimiento ajeno. φ aprende del mismo corpus que θ, así
    que θ no puede superar a φ; φ es su techo.
  • --theta-train adapter acerca la estructura al paper (tronco congelado, solo
    ξ-entrada y cabezas entrenables), pero el tronco congelado sigue siendo φ,
    no un modelo preentrenado aparte.
  • La cabeza de imagen de 8 capas se sustituye por las dos ramas lineales del
    paper (codebook + «wide»).

Respecto a diffusion_composer.py v4:
  • Mismos subcomandos (prepare, train, encode, compose, transfer, style-corpus,
    inpaint, reconstruct, round-trip, inspect), misma paleta, mismos perfiles
    de tensión, mismos modos de compose y mismo renderer MIDI.
  • --ddim-steps pasa a ser --steps (se acepta el nombre antiguo): rondas MaskGIT
    de φ, usadas solo en denoise / transfer / --sampler maskgit. --eta se acepta
    e ignora. --pos-weight y --decoder-dropout vuelven a tener efecto (tokenizador).
  • Umbral de binarización: --threshold fijo > --threshold-pct > 0.5 por defecto
    (el decoder VQ con BCE da salidas bimodales; el percentil 99 ya no hace falta).
  • denoise: --strength es la fracción de códigos del compás original que se
    re-generan (0 = copia a nivel de tokenizador, 1 = libre).
  • style-corpus / encode: z_style es la media del codificador de estilo sobre
    TODAS las ventanas de la obra (antes, solo los primeros compases).
  • Nuevos: --sampler maskgit (línea base multi-paso con φ, para comparar),
    --candidates N (best-of-N con el juez φ, barato porque cada candidato es
    1 forward), --seed, --checkpoint best|last, reconstruct --stage, inspect codebook.
  • CORRECCIONES en el preprocesado (afectan a los .npz; hay que volver a
    ejecutar prepare, y un aviso lo recuerda si se leen .npz antiguos):
      – PianoRollConverter.notes_to_roll recibía ticks por compás y los
        multiplicaba otra vez por 4: el contenido quedaba comprimido ×4 en el
        tiempo (una obra de 16 compases ocupaba los 4 primeros) y las notas
        más cortas que un tick del roll (percusión) desaparecían. Ahora
        respeta la duración del compás y toda nota ocupa al menos un tick.
      – La tensión de cada ventana se tomaba del compás central y no del
        objetivo (el último), que es el que condiciona compose; ahora es el
        objetivo.
  • Limitación de inpaint: los huecos se generan de izquierda a derecha, sin
    condicionar en el compás conocido posterior al hueco.

────────────────────────────────────────────────────────────────────────────
Modos de uso (subcomandos)
────────────────────────────────────────────────────────────────────────────
  prepare       MIDI corpus → piano rolls segmentados por rol (.npz). Con
                --enrich el vector de condicionamiento crece de 8D a 23D
                (mscz2vec); con --enrich-external lee un .vec junto a cada MIDI.
  train         Entrena por fases (--phase all|tokenizer|masked|decision):
                  tokenizer  VQ de compás.                  --tokenizer-epochs
                  masked     φ, modelo enmascarado.         --epochs
                  decision   θ, generador de un paso.       --decision-epochs
                Cada fase tiene su checkpoint; --resume reanuda y omite las
                fases terminadas. Las fases masked y decision leen la
                arquitectura (y los roles) de model_config.json.
  encode        MIDI de referencia → z_style (.json).
  compose       Genera una obra nueva, compás a compás. Modos (--mode):
                  sample    condicionada en el estilo de --input.
                  denoise   re-genera una fracción --strength de los códigos de
                            --input (0 = copia, 1 = libre).
                  blend     mezcla el estilo de varios --inputs según --weights.
                  sweep     interpola el estilo de 2 o más --inputs a lo largo
                            de los compases.
                Muestreo (--sampler): jeveration (1 forward por compás; defecto)
                o maskgit (multi-paso con φ).
  transfer      Transfiere el estilo de un corpus A → B a una canción:
                z_nuevo = z_canción + strength · (z_B − z_A); con --progressive
                la fuerza crece de 0 a --strength.
  style-corpus  Centroide de estilo de una carpeta de MIDIs (.json).
  inpaint       Rellena los compases vacíos conservando los que tienen notas.
  reconstruct   Diagnóstico. --stage tokenizer: MIDI → códigos → MIDI y F1 de
                píxeles (techo de fidelidad de cualquier generación).
                --stage generator: φ reconstruye una fracción re-enmascarada.
  round-trip    Diagnóstico: MIDI → piano roll → MIDI sin modelo.
  inspect       Diagnóstico de datos (.npz), curvas por fase (loss_curve) y uso
                del codebook / F1 del tokenizador (codebook).
  Orden de diagnóstico: round-trip (parser) → reconstruct --stage tokenizer
  (F1 < 0.6: tokenizador insuficiente) → reconstruct --stage generator (φ) →
  compose --sampler maskgit frente a --sampler jeveration (θ).

────────────────────────────────────────────────────────────────────────────
Entradas y salidas
────────────────────────────────────────────────────────────────────────────
  prepare       Un .npz por MIDI en --output-dir (mismo formato que
                diffusion_composer; meta_json incluye converter='v2').
  train         En --model-dir: model_config.json (model_version
                «v1_jeveration»), por fase <fase>_best.pt, <fase>_last.pt y
                <fase>_checkpoint.pt, e history.json (pérdidas por fase).
                Métricas de validación: tokenizer = loss/f1/ppl; masked =
                CE/acc; decision = judge (CE de φ sobre muestras de θ) frente
                a real (CE de φ sobre códigos reales): fiel cuando coinciden,
                ≪ real indica colapso, ≫ real incoherencia (se guarda el
                mejor por |judge − real|).
  encode        --output (defecto <entrada>.style.json): z_style, z_context
                (media de códigos) y tensión media.
  style-corpus  --output (defecto z_corpus_<carpeta>.json): centroide, nº de
                ficheros y cohesión.
  compose       --output (defecto output.mid); requiere --palette (JSON con
                programa, canal y velocidad por rol; {} usa la paleta por defecto).
  transfer      --output (defecto transfer_output.mid).
  inpaint       --output (defecto output_inpaint.mid), con mapa de compases.
  reconstruct / round-trip   output_recon.mid / output_roundtrip.mid.

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  Consulta «<subcomando> --help» y el bloque de parámetros de abajo. Las
  específicas de este script:
  train
    --codebook-size N (2048)  --code-dim N (64)  --time-stride N (4)
    --pitch-stride N (8)      Nº de códigos por compás: ⌈res/time⌉·⌈pitch/pitch⌉.
                       Más códigos = más fidelidad y más coste (atención).
    --base-channels N (64)  --pos-weight F (5.0)  --decoder-dropout F (0.1)
    --d-model N (512)  --layers N (8)  --heads N (8)    Tamaño de θ, φ y ψ.
    --context-dropout F (0.2)   Oculta el contexto en la fase masked (permite CFG).
    --rho F (0.6)  --sigma F (0.1)   Estado aleatorio compartido ξ.
    --decision-lr F (5e-6)  --correction-frac F (0.25)  --correction-weight F (1.0)
    --correction-samples F (0.5)  --correction-rounds N (4)  --cfg-scale F (3.0)
    --seed N   --phase   --tokenizer-epochs N   --decision-epochs N
    --theta-train full|adapter   adapter: tronco de θ congelado (= φ); solo se
                       entrenan la entrada ξ y las cabezas. Pruébese con un
                       --decision-lr mayor (p. ej. 1e-4).
    --contrast-weight F (0.1)  --contrast-temp F (0.1)  --contrast-min-gap N
                       Contraste de estilo (fase masked). Mejor --batch-size ≥ 64.
  compose
    --sampler jeveration|maskgit   --candidates N   --cfg-scale F   --seed N
    --steps N (--ddim-steps)   --checkpoint best|last
  reconstruct   --stage tokenizer|generator   --strength F (0.15)
  inpaint       --resample N (candidatos por hueco)   --seed N

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[prepare]
--input-dir         dir   io=in required
--output-dir        dir   io=out required
--resolution        int   default=48  # Ticks por compás (default: 48)
--window-bars       int   default=4  # Compases por ventana (default: 4)
--report            bool  default=false
--enrich            bool  default=false  # Enriquecer el vector de condicionamiento con mscz2vec (tensión armónica + estabilidad tonal…
--mscz2vec-path     file  io=in  # Ruta al script mscz2vec.py (opcional si está en el PATH o en el mismo directorio)
--enrich-external   bool  default=false  # Cargar vector externo .vec junto a cada MIDI (mismo nombre, extensión .vec).
--disable-roles     list  of=enum values=melody|counterpoint|accompaniment|bass|percussion  # Roles a excluir del preprocesado. Valores: melody, counterpoint, accompaniment, bass, percus…
--pitch-range       int     # Limitar el piano roll a N valores MIDI centrados en Do central (MIDI 60). Ej: --pitch-range…
[train]
--data-dir          dir   io=in required
--model-dir         dir   io=out required
--phase             enum  values=all|tokenizer|masked|decision default=all  # Fase a entrenar (default: all)
--epochs            int   default=300  # Épocas de la fase masked (default: 300)
--tokenizer-epochs  int   default=100  # Épocas de la fase tokenizer (default: 100)
--decision-epochs   int   default=50  # Épocas de la fase decision (default: 50)
--batch-size        int   default=16
--lr                float default=0.0001  # LR de las fases tokenizer y masked (default: 1e-4)
--decision-lr       float default=5e-06  # LR de θ y ψ en la fase decision (default: 5e-6, como el paper)
--patience          int   default=50
--resume            bool  default=false  # Reanudar desde el último checkpoint de cada fase
--seed              int
--disable-roles     list  of=enum values=melody|counterpoint|accompaniment|bass|percussion  # Roles a excluir; debe coincidir con el usado en prepare.
--style-dim         int   default=16
--codebook-size     int   default=2048  # Entradas del codebook VQ (default: 2048)
--code-dim          int   default=64  # Dimensión de cada código (default: 64)
--time-stride       int   default=4  # Ticks del compás por celda de código (default: 4)
--pitch-stride      int   default=8  # Semitonos por celda de código (default: 8). N = ⌈res/time⌉·⌈pitch/pitch-stride⌉
--base-channels     int   default=64  # Canales base del tokenizador (múltiplo de 8; default: 64)
--pos-weight        float default=5.0  # Peso de las notas activas en la BCE del tokenizador (default: 5.0)
--decoder-dropout   float default=0.1  # Dropout del decoder del tokenizador (default: 0.1)
--d-model           int   default=512
--layers            int   default=8
--heads             int   default=8
--context-dropout   float default=0.2  # Prob. de ocultar el contexto en la fase masked, para poder usar CFG (default: 0.2)
--rho               float default=0.6  # Prob. de enmascarar cada posición del estado aleatorio ξ (default: 0.6)
--sigma             float default=0.1  # Ruido gaussiano sobre ξ (default: 0.1)
--theta-train       enum  values=full|adapter default=full  # Fase decision: full entrena todo θ; adapter congela el tronco de θ (= φ) y entrena solo la entrada ξ y las cabezas
--correction-frac   float default=0.25  # Fracción final de la fase decision con corrección guiada (default: 0.25)
--correction-weight float default=1.0  # λ de la pérdida de corrección (default: 1.0)
--correction-samples float default=0.5  # Fracción del batch que recibe corrección (default: 0.5)
--correction-rounds int   default=4  # Rondas con que φ completa las posiciones de baja confianza (default: 4)
--cfg-scale         float default=3.0  # Guía sin clasificador de φ en la corrección (default: 3.0, como el paper)
--contrast-weight   float default=0.1 min=0  # λ de la pérdida contrastiva de z_style (fase masked); 0 = sin ella
--contrast-temp     float default=0.1  # Temperatura de la pérdida contrastiva
--contrast-min-gap  int     # Compases mínimos entre los dos fragmentos (default: los de contexto)
--latent-dim       int   advanced  # Heredado de diffusion_composer: aceptado e ignorado (usa --code-dim)
--diffusion-steps  int   advanced  # Heredado de diffusion_composer: aceptado e ignorado
[encode]
--input             file  io=in required
--model-dir         dir   io=in required
--output            file  io=out ext=json
[compose]
--model-dir         dir   io=in required
--palette           file  io=in required
--mode              enum  values=sample|denoise|blend|sweep default=sample
--bars              int   default=32
--tension           str   default=arch
--output            str   default=output.mid
--bpm               float default=120.0
--temperature       float default=1.0  # Temperatura de muestreo de los códigos (default: 1.0; 0 = argmax)
--steps             int   default=8 alias=--ddim-steps  # Rondas MaskGIT de φ (denoise y --sampler maskgit; default: 8). --ddim-steps se acepta como a…
--strength          float default=0.7  # [denoise] Fracción de códigos re-generados: 0=copia, 1=libre (default: 0.7)
--input             file  io=in
--inputs            list  of=file io=in
--weights           list  of=float
--sampler           enum  values=jeveration|maskgit default=jeveration  # jeveration: 1 forward (θ); maskgit: multi-paso con φ (default: jeveration)
--candidates        int   default=1  # Candidatos por compás; gana el mejor según el juez φ (default: 1)
--cfg-scale         float default=3.0  # Guía hacia el contexto en las rondas de φ (default: 3.0; 1 = sin guía)
--seed              int     # Semilla para resultados reproducibles
--checkpoint        enum  values=best|last default=best  # Checkpoint de la fase decision (default: best)
--threshold-pct     float   # Percentil del umbral adaptativo (opcional; sin él se usa 0.5).
--adaptive-per-bar  bool  default=false  # Umbral por compás: los compases cuyo máximo no alcanza el global usan max×0.5.
--fixed-context     bool  default=false  # [denoise] Usar como contexto los compases del MIDI original, no los generados.
--threshold         float   # Umbral fijo de binarización (0.0–1.0). Tiene prioridad sobre --threshold-pct.
--eta             float advanced  # Heredado de diffusion_composer: aceptado e ignorado
[style-corpus]
--input-dir         dir   io=in required
--model-dir         dir   io=in required
--output            file  io=out ext=json  # Ruta del .json de salida (default: z_corpus_<carpeta>.json)
[transfer]
--input             file  io=in required  # MIDI de entrada (estilo A)
--model-dir         dir   io=in required
--palette           file  io=in required
--style-from        file  io=in required  # Centroide del corpus origen A (.json de style-corpus o encode)
--style-to          file  io=in required  # Centroide del corpus destino B (.json de style-corpus o encode)
--strength          float default=0.8  # Desplazamiento de estilo: 0=sin cambio, 1=traslación completa (default: 0.8)
--progressive       bool  default=false  # Interpolar progresivamente A→B a lo largo de los compases
--denoise-strength  float default=0.6  # Fracción de códigos re-generados por compás: 0=copia, 1=libre (default: 0.6)
--steps             int   default=8 alias=--ddim-steps  # Rondas MaskGIT de φ (default: 8; --ddim-steps como alias)
--cfg-scale         float default=1.0  # Guía hacia el contexto (default: 1.0 = sin guía, para que mande el estilo)
--temperature       float default=1.0
--seed              int
--checkpoint        enum  values=best|last default=best
--bpm               float default=120.0
--threshold-pct     float
--threshold         float
--output            file  default=transfer_output.mid io=out ext=mid
--eta             float advanced  # Heredado de diffusion_composer: aceptado e ignorado
[round-trip]
--input             file  io=in required
--model-dir         dir   io=in  # Si se indica, lee resolución, roles y rango de pitch desde model_config.json.
--resolution        int   default=48
--disable-roles     list  of=enum values=melody|counterpoint|accompaniment|bass|percussion
--pitch-range       int
--palette           file  io=in
--output            file  default=output_roundtrip.mid io=out ext=mid
--bpm               float default=120.0
[inpaint]
--model-dir         dir   io=in required
--input             file  io=in required  # MIDI con compases vacíos a rellenar
--palette           file  io=in
--output            file  default=output_inpaint.mid io=out ext=mid
--resample          int   default=1  # Candidatos por compás vacío; gana el mejor según el juez φ (default: 1; 4-8 mejoran coherencia)
--temperature       float default=1.0
--seed              int
--checkpoint        enum  values=best|last default=best
--threshold         float   # Umbral de binarización (default: 0.5)
--bpm               float default=120.0
--ddim-steps       int   advanced  # Heredado de diffusion_composer: aceptado e ignorado
[reconstruct]
--model-dir         dir   io=in required
--input             file  io=in required
--stage             enum  values=tokenizer|generator default=tokenizer  # tokenizer: encode→decode; generator: φ rellena códigos re-enmascarados
--strength          float default=0.15  # [generator] Fracción de códigos re-enmascarados (default: 0.15)
--palette           file  io=in
--output            file  default=output_recon.mid io=out ext=mid
--bpm               float default=120.0
--threshold         float   # Umbral fijo de binarización (default: 0.5)
[inspect]
--what              list  of=enum values=npz|loss_curve|codebook|style
--data-dir          dir   io=in
--model-dir         dir   io=in
--file              str
--window            int   default=0
--bars-show         int   default=4
--roles             list  of=enum values=melody|counterpoint|accompaniment|bass|percussion
--no-roll           bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  # Preparar (los .npz de diffusion_composer NO sirven: ver correcciones):
  python jeveration_composer.py prepare --input-dir midis/ --output-dir data/ --report
  python jeveration_composer.py prepare --input-dir midis/ --output-dir data_small/ \
      --disable-roles percussion counterpoint --pitch-range 48

  # Entrenar las tres fases seguidas (con roles reducidos, mismos que en prepare):
  python jeveration_composer.py train --data-dir data_small/ --model-dir model_jev/ \
      --disable-roles percussion counterpoint --tokenizer-epochs 100 --epochs 300 \
      --decision-epochs 50 --batch-size 16

  # O fase a fase / reanudando:
  python jeveration_composer.py train --data-dir data/ --model-dir model_jev/ --phase tokenizer
  python jeveration_composer.py reconstruct --model-dir model_jev/ --input ref.mid
  python jeveration_composer.py train --data-dir data/ --model-dir model_jev/ --phase masked
  python jeveration_composer.py train --data-dir data/ --model-dir model_jev/ --phase decision
  python jeveration_composer.py train --data-dir data/ --model-dir model_jev/ --resume

  # Estilo de una referencia:
  python jeveration_composer.py encode --input ref.mid --model-dir model_jev/

  # Obra nueva (1 forward por compás) y variantes:
  python jeveration_composer.py compose --model-dir model_jev/ --palette palette.json \
      --mode sample --input ref.mid --bars 32 --tension arch --seed 7
  python jeveration_composer.py compose --model-dir model_jev/ --palette palette.json \
      --input ref.mid --candidates 8            # best-of-8 con el juez φ
  python jeveration_composer.py compose --model-dir model_jev/ --palette palette.json \
      --input ref.mid --sampler maskgit --steps 16      # línea base multi-paso

  # Variar una obra:
  python jeveration_composer.py compose --model-dir model_jev/ --palette palette.json \
      --mode denoise --input ref.mid --strength 0.3 --fixed-context

  # Morphing (sweep) y mezcla (blend):
  python jeveration_composer.py compose --model-dir model_jev/ --palette palette.json \
      --mode sweep --inputs a.mid b.mid --bars 32
  python jeveration_composer.py compose --model-dir model_jev/ --palette palette.json \
      --mode blend --inputs a.mid b.mid --weights 0.7 0.3 --bars 32

  # Transferencia de estilo de un corpus A a un corpus B:
  python jeveration_composer.py style-corpus --input-dir midis_A/ --model-dir model_jev/ --output z_A.json
  python jeveration_composer.py style-corpus --input-dir midis_B/ --model-dir model_jev/ --output z_B.json
  python jeveration_composer.py transfer --input cancion.mid --model-dir model_jev/ \
      --palette palette.json --style-from z_A.json --style-to z_B.json --strength 0.8 --progressive

  # Rellenar compases vacíos (4 candidatos por hueco):
  python jeveration_composer.py inpaint --model-dir model_jev/ --input con_huecos.mid \
      --palette palette.json --resample 4 --output relleno.mid

  # Diagnóstico:
  python jeveration_composer.py round-trip --input ref.mid --model-dir model_jev/
  python jeveration_composer.py reconstruct --model-dir model_jev/ --input ref.mid --stage tokenizer
  python jeveration_composer.py reconstruct --model-dir model_jev/ --input ref.mid --stage generator
  python jeveration_composer.py inspect --what loss_curve codebook --model-dir model_jev/ --data-dir data/

  # Contraste de estilo reutilizando un tokenizador ya entrenado:
  mkdir model_v2 && cp model_jev/model_config.json model_jev/tokenizer_best.pt model_v2/
  python jeveration_composer.py train --data-dir data/ --model-dir model_v2/ \
      --phase masked --batch-size 64 --contrast-weight 0.1
  python jeveration_composer.py inspect --what style --model-dir model_v2/ --data-dir data/

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
mido, numpy, torch. mscz2vec.py (y music21) solo para prepare --enrich.
Referencias: diffusion_composer.py (v4) y Jeveration-main (inferencia del paper).
"""
import argparse
import json
import os
import sys
import textwrap
from pathlib import Path


# ══════════════════════════════════════════════════════════════════════════════
#  CONSTANTES GLOBALES
# ══════════════════════════════════════════════════════════════════════════════

ROLES = ['melody', 'counterpoint', 'accompaniment', 'bass', 'percussion']

ROLE_RANGES = {
    'melody':        (60, 96),
    'counterpoint':  (52, 84),
    'accompaniment': (48, 84),
    'bass':          (28, 55),
    'percussion':    (0,  127),
}

GM_ROLE_HINTS = {
    43: 'bass', 42: 'bass', 58: 'bass', 70: 'bass',
    73: 'melody', 72: 'melody', 56: 'melody', 40: 'melody',
    68: 'counterpoint', 71: 'counterpoint', 41: 'counterpoint',
    48: 'accompaniment', 49: 'accompaniment',
    19: 'accompaniment', 52: 'accompaniment',
    88: 'accompaniment', 89: 'accompaniment',
}

TICKS_PER_BAR_DEFAULT = 48
WINDOW_BARS_DEFAULT   = 4
PITCH_CLASSES         = 128
MIDI_CENTER           = 60   # Do central


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path


def _pitch_range(n: int | None) -> tuple[int, int] | None:
    """
    Devuelve (pitch_lo, pitch_hi) — rango MIDI inclusivo de n notas centrado
    en Do central (MIDI 60).  n debe ser par o impar; si es None devuelve None
    (= sin recorte, usa los 128 valores completos).

    Ejemplos:
        n=48  → (36, 83)   — 24 notas por debajo y 24 por encima de C4
        n=24  → (48, 71)
    """
    if n is None:
        return None
    half = n // 2
    lo   = max(0,   MIDI_CENTER - half)
    hi   = min(127, lo + n - 1)
    # Ajustar lo si hi tocó el límite superior
    lo   = hi - n + 1
    lo   = max(0, lo)
    return (lo, hi)


def _crop_pitch(roll: 'np.ndarray', pitch_lo: int, pitch_hi: int) -> 'np.ndarray':
    """
    Recorta el eje de pitch de un piano roll.
    roll shape: (..., 128)  →  (..., pitch_hi - pitch_lo + 1)
    """
    return roll[..., pitch_lo: pitch_hi + 1]


def _pad_pitch(roll: 'np.ndarray', pitch_lo: int, n_full: int = 128) -> 'np.ndarray':
    """
    Devuelve el piano roll a sus 128 dimensiones de pitch insertando ceros
    fuera del rango activo.  roll shape: (..., n_crop) → (..., 128)
    """
    import numpy as np
    n_crop = roll.shape[-1]
    prefix = pitch_lo
    suffix = n_full - pitch_lo - n_crop
    pad_widths = [(0, 0)] * (roll.ndim - 1) + [(prefix, suffix)]
    return np.pad(roll, pad_widths, mode='constant')


# ══════════════════════════════════════════════════════════════════════════════
#  UTILIDADES MIDI COMUNES  (idénticas a latent_composer.py)
# ══════════════════════════════════════════════════════════════════════════════

def _load_midi(path: str):
    import mido
    return mido.MidiFile(path)


def _extract_note_lists(mid):
    active = {}
    result = {}
    for ti, track in enumerate(mid.tracks):
        abs_tick = 0
        prog     = 0
        for msg in track:
            abs_tick += msg.time
            if msg.type == 'program_change':
                prog = msg.program
            if msg.type in ('note_on', 'note_off'):
                ch  = msg.channel
                key = (ti, ch, msg.note)
                on  = msg.type == 'note_on' and msg.velocity > 0
                if on:
                    active[key] = (abs_tick, msg.velocity, prog)
                else:
                    if key in active:
                        st, vel, pr = active.pop(key)
                        stream_key  = (ti, ch)
                        result.setdefault(stream_key, []).append(
                            (st, abs_tick, msg.note, vel, pr))
    return result


def _ticks_per_bar(mid) -> int:
    return mid.ticks_per_beat * 4


def _std(values: list) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5


# ══════════════════════════════════════════════════════════════════════════════
#  ASIGNACIÓN DE ROLES  (RoleAssigner) — idéntico a latent_composer.py
# ══════════════════════════════════════════════════════════════════════════════

class RoleAssigner:
    def assign(self, mid) -> dict:
        note_lists = _extract_note_lists(mid)
        if not note_lists:
            return {}
        profiles = self._build_profiles(note_lists, mid)
        return self._resolve_roles(profiles)

    def _build_profiles(self, note_lists, mid):
        tpb_raw   = mid.ticks_per_beat
        total_dur = max(n[1] for notes in note_lists.values() for n in notes) if note_lists else 1
        profiles  = []
        for (ti, ch), notes in note_lists.items():
            if not notes:
                continue
            pitches   = [n[2] for n in notes]
            durations = [n[1] - n[0] for n in notes]
            program   = notes[0][4]
            pitch_mean  = sum(pitches) / len(pitches)
            pitch_range = max(pitches) - min(pitches)
            density     = len(notes) / max(total_dur / tpb_raw, 1)
            polyphony   = self._mean_polyphony(notes)
            profiles.append({
                'key': (ti, ch), 'channel': ch, 'program': program,
                'pitch_mean': pitch_mean, 'pitch_range': pitch_range,
                'density': density, 'polyphony': polyphony,
                'n_notes': len(notes),
            })
        return profiles

    @staticmethod
    def _mean_polyphony(notes):
        if len(notes) < 2:
            return 1.0
        events = []
        for (st, en, *_) in notes:
            events.append((st, 1))
            events.append((en, -1))
        events.sort()
        current = 0
        samples = []
        for _, delta in events:
            current += delta
            samples.append(max(current, 0))
        return sum(samples) / len(samples) if samples else 1.0

    def _resolve_roles(self, profiles):
        if not profiles:
            return {}
        assigned   = {}
        unassigned = []
        for p in profiles:
            if p['channel'] == 9:
                if 'percussion' not in assigned:
                    assigned['percussion'] = p['key']
            else:
                unassigned.append(p)

        remaining_roles = [r for r in ROLES if r != 'percussion']

        if len(unassigned) == 1:
            p  = unassigned[0]
            pm = p['pitch_mean']
            if pm >= 60:   role = 'melody'
            elif pm >= 52: role = 'counterpoint'
            elif pm >= 44: role = 'accompaniment'
            else:          role = 'bass'
            assigned[role] = p['key']
            return assigned

        def norm(lst, key):
            vals = [p[key] for p in unassigned]
            lo, hi = min(vals), max(vals)
            span = hi - lo or 1
            return {p['key']: (p[key] - lo) / span for p in unassigned}

        if not unassigned:
            return assigned

        n_pm   = norm(unassigned, 'pitch_mean')
        n_pr   = norm(unassigned, 'pitch_range')
        n_poly = norm(unassigned, 'polyphony')
        n_dens = norm(unassigned, 'density')

        def score(p, role):
            k = p['key']
            hint_bonus = 0.25 if GM_ROLE_HINTS.get(p['program']) == role else 0.0
            if role == 'melody':
                return 0.40 * n_pm[k] + 0.35 * n_pr[k] + 0.15 * (1 - n_poly[k]) + hint_bonus
            elif role == 'counterpoint':
                mid_pm = abs(n_pm[k] - 0.65)
                return 0.30 * (1 - mid_pm) + 0.25 * n_pr[k] + 0.20 * (1 - n_poly[k]) + hint_bonus
            elif role == 'accompaniment':
                mid_pm = abs(n_pm[k] - 0.50)
                return 0.40 * n_poly[k] + 0.25 * (1 - mid_pm) + 0.15 * n_dens[k] + hint_bonus
            elif role == 'bass':
                return 0.50 * (1 - n_pm[k]) + 0.25 * (1 - n_pr[k]) + hint_bonus
            return 0.0

        score_matrix = {p['key']: {r: score(p, r) for r in remaining_roles} for p in unassigned}
        taken_keys   = set()
        taken_roles  = set()
        pairs = [(score_matrix[p['key']][r], r, p['key']) for p in unassigned for r in remaining_roles]
        pairs.sort(key=lambda x: -x[0])
        for sc, role, key in pairs:
            if role not in taken_roles and key not in taken_keys:
                assigned[role] = key
                taken_roles.add(role)
                taken_keys.add(key)
        return assigned


# ══════════════════════════════════════════════════════════════════════════════
#  PIANO ROLL CONVERTER

# ══════════════════════════════════════════════════════════════════════════════
#  SEPARACIÓN DE NOTAS REPETIDAS (roll_codec.separate_repeats, copia local)
#  El roll de un canal fundía dos notas seguidas de igual altura en una sola
#  (≈30 % de las notas en partitura exacta). Se deja un paso vacío entre ambas.
#  Desactivar con SEPARATE_REPEATS = False (reproduce el comportamiento anterior).
# ══════════════════════════════════════════════════════════════════════════════
SEPARATE_REPEATS = True


def separate_repeats(notes, ticks_bar_raw, resolution, end_inclusive=False):
    """
    notes = [(start, end, pitch, vel, extra), ...] en ticks reales del MIDI.
    Devuelve una copia en la que, para cada par de notas CONSECUTIVAS de la misma
    altura cuyos pasos de roll se tocarían, la primera termina un paso antes.

    ticks_bar_raw : ticks reales por compás (el roll cuantiza con q = ticks_bar_raw/resolution)
    end_inclusive : True si el rasterizador marca también el paso del final
                    (cycle_gan_style_transfer usa tick_e + 1)

    La nota acortada conserva al menos 2 pasos: los decodificadores borran celdas
    aisladas de 1 paso. Si no cabe (notas de ≤ 2 pasos pegadas), se deja como estaba.
    """
    q = ticks_bar_raw / float(resolution)
    inc = 1 if end_inclusive else 0
    by_pitch = {}
    for i, n in enumerate(notes):
        by_pitch.setdefault(n[2], []).append(i)
    out = list(notes)
    for idx in by_pitch.values():
        idx.sort(key=lambda i: notes[i][0])
        for a, b in zip(idx, idx[1:]):
            na, nb = out[a], out[b]
            qs_a, qs_b = int(na[0] / q), int(nb[0] / q)
            qe_a = int(na[1] / q) + inc                 # fin EXCLUSIVO en pasos de roll
            if qs_b <= qs_a or qe_a < qs_b:             # unísono simultáneo / ya hay hueco
                continue
            new_qe = qs_b - 1                           # deja el paso qs_b-1 vacío
            if new_qe - qs_a < 2:
                continue
            new_end = (new_qe - inc + 0.5) * q          # +0.5q: robusto al redondeo
            out[a] = (na[0], new_end) + tuple(na[2:])
    return out


# ══════════════════════════════════════════════════════════════════════════════

class PianoRollConverter:
    def __init__(self, resolution: int = TICKS_PER_BAR_DEFAULT,
                 window_bars: int = WINDOW_BARS_DEFAULT):
        self.resolution  = resolution
        self.window_bars = window_bars

    def notes_to_roll(self, notes, ticks_bar, n_bars) -> 'np.ndarray':
        if SEPARATE_REPEATS:
            notes = separate_repeats(notes, ticks_bar, self.resolution)
        return self._notes_to_roll_raw(notes, ticks_bar, n_bars)

    def _notes_to_roll_raw(self, notes, ticks_bar, n_bars) -> 'np.ndarray':
        """ticks_bar = ticks MIDI por COMPÁS (ticks_per_beat·4). Corrección respecto a
        diffusion_composer.py: allí el parámetro se multiplicaba otra vez por 4 y el
        contenido quedaba comprimido ×4 en los primeros compases; además las notas
        más cortas que un tick del roll (percusión) desaparecían."""
        import numpy as np
        roll = np.zeros((n_bars, self.resolution, PITCH_CLASSES), dtype=np.float32)
        ticks_per_internal = ticks_bar / self.resolution
        for (start, end, pitch, vel, _) in notes:
            bar_s    = int(start / ticks_bar)
            tick_s   = min(int((start % ticks_bar) / ticks_per_internal), self.resolution - 1)
            bar_e    = int(end   / ticks_bar)
            tick_e   = int((end   % ticks_bar) / ticks_per_internal)
            if bar_s >= n_bars:
                continue
            if bar_s == bar_e:
                roll[bar_s, tick_s:min(max(tick_e, tick_s + 1), self.resolution), pitch] = 1.0
            else:
                roll[bar_s, tick_s:, pitch] = 1.0
                for b in range(bar_s + 1, min(bar_e, n_bars)):
                    roll[b, :, pitch] = 1.0
                if bar_e < n_bars:
                    roll[bar_e, :tick_e, pitch] = 1.0
        return roll

    def roll_to_windows(self, roll) -> 'np.ndarray':
        import numpy as np
        n_bars  = roll.shape[0]
        n_pitch = roll.shape[2]   # puede ser < 128 si se recortó
        if n_bars < self.window_bars:
            return np.zeros((0, self.window_bars, self.resolution, n_pitch),
                            dtype=np.float32)
        n_windows = n_bars - self.window_bars + 1
        windows   = np.stack([roll[i:i + self.window_bars]
                               for i in range(n_windows)])
        return windows


# ══════════════════════════════════════════════════════════════════════════════
#  EXTRACTOR DE TENSIÓN
# ══════════════════════════════════════════════════════════════════════════════

class TensionExtractor:
    TENSION_DIM = 8

    def extract_bar_vectors(self, role_rolls: dict, bars: int) -> 'np.ndarray':
        import numpy as np
        # Inferir n_pitch desde los rolls (puede ser < 128 si se usó --pitch-range)
        n_pitch = next(iter(role_rolls.values())).shape[-1] if role_rolls else PITCH_CLASSES
        vectors = np.zeros((bars, self.TENSION_DIM), dtype=np.float32)
        for bar in range(bars):
            combined    = np.zeros((n_pitch,), dtype=np.float32)
            total_events = 0
            resolution   = None
            for role, roll in role_rolls.items():
                if bar >= roll.shape[0]:
                    continue
                bar_roll  = roll[bar]
                resolution = bar_roll.shape[0]
                active    = bar_roll.max(axis=0)
                combined  = np.maximum(combined, active)
                total_events += bar_roll.sum()
            if resolution is None or resolution == 0:
                continue
            pitches_active = np.where(combined > 0)[0]
            n_active       = len(pitches_active)
            capacity       = resolution * n_pitch
            tension        = self._lerdahl_proxy(pitches_active)
            density        = min(float(total_events) / max(capacity * len(role_rolls), 1) * 20, 1.0)
            poly           = min(n_active / 12.0, 1.0)
            reg_mean       = float(np.mean(pitches_active)) / max(n_pitch - 1, 1) if n_active > 0 else 0.5
            reg_spread     = float(np.ptp(pitches_active)) / max(n_pitch - 1, 1) if n_active > 1 else 0.0
            vel_mean       = 0.5
            rhythm_density = 0.0
            if 'melody' in role_rolls and bar < role_rolls['melody'].shape[0]:
                mel = role_rolls['melody'][bar]
                active_per_tick = mel.sum(axis=1)
                changes = float(np.sum(np.diff(active_per_tick) != 0))
                rhythm_density = changes / max(resolution - 1, 1)
            arousal = 0.5 * min(density * 2, 1.0) + 0.5 * rhythm_density
            vectors[bar] = [tension, density, poly, reg_mean,
                            reg_spread, vel_mean, rhythm_density, arousal]
        return vectors

    @staticmethod
    def _lerdahl_proxy(pitches_active) -> float:
        import numpy as np
        if len(pitches_active) < 2:
            return 0.0
        DISSONANT = {1, 2, 6, 10, 11}
        count = 0
        pairs = 0
        pcs   = pitches_active % 12
        for i in range(len(pcs)):
            for j in range(i + 1, len(pcs)):
                iv = abs(int(pcs[i]) - int(pcs[j])) % 12
                iv = min(iv, 12 - iv)
                if iv in DISSONANT:
                    count += 1
                pairs += 1
        return count / pairs if pairs > 0 else 0.0


# ══════════════════════════════════════════════════════════════════════════════
#  ENRIQUECIMIENTO CON MSCZ2VEC (opcional, requiere music21)
# ══════════════════════════════════════════════════════════════════════════════

# Dimensión del vector de tensión enriquecido:
#   8  (TensionExtractor básico)
# + 1  (tensión armónica por compás, de harmonic_tension_profile)
# + 1  (estabilidad tonal por compás, de tonal_stability_profile)
# + 12 (tonalidad: one-hot de las 12 clases de pitch)
# + 1  (modo: 1.0=mayor, 0.0=menor)
# = 23 dimensiones
ENRICHED_TENSION_DIM = 23


def _enrich_with_mscz2vec(midi_path: str, total_bars: int,
                           mscz2vec_path: str = None) -> 'np.ndarray | None':
    """
    Extrae vectores de condicionamiento enriquecidos usando mscz2vec.

    Devuelve array (total_bars, 15) con:
        [0]    tensión armónica por compás (harmonic_tension_profile)
        [1]    estabilidad tonal por compás (tonal_stability_profile)
        [2:14] tonalidad: one-hot 12 clases de pitch (Do=0 ... Si=11)
        [14]   modo: 1.0=mayor, 0.0=menor

    Si music21 o mscz2vec no están disponibles, devuelve None silenciosamente.
    """
    import numpy as np

    ENRICH_DIM = 15  # solo la parte añadida (sin los 8 básicos)

    try:
        # Intentar importar music21
        import music21
        from music21 import converter as m21_converter
    except ImportError:
        return None

    # Importar mscz2vec
    try:
        if mscz2vec_path:
            import importlib.util
            spec = importlib.util.spec_from_file_location('mscz2vec', mscz2vec_path)
            mod  = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        else:
            import mscz2vec as mod
    except (ImportError, Exception):
        return None

    try:
        # Suprimir prints de debug de mscz2vec
        import io, contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            score = m21_converter.parse(midi_path)

            # 1. Tensión armónica por compás
            tension_data = mod.harmonic_tension_profile(score)
            harm_tension = tension_data.get('tension_values', []) if tension_data else []

            # 2. Estabilidad tonal por compás
            stability_data = mod.tonal_stability_profile(score)
            tonal_stab = (stability_data.get('stability_smoothed', [])
                         if stability_data else [])

            # 3. Tonalidad global → one-hot + modo
            try:
                key = score.analyze('key')
                tonic_pc  = key.tonic.pitchClass        # 0–11
                is_major  = 1.0 if key.mode == 'major' else 0.0
            except Exception:
                tonic_pc  = 0
                is_major  = 0.5

        # Construir array (total_bars, ENRICH_DIM)
        result = np.zeros((total_bars, ENRICH_DIM), dtype=np.float32)

        for bar in range(total_bars):
            # Tensión armónica (interpolar si hay menos compases que total_bars)
            if harm_tension:
                idx = min(bar, len(harm_tension) - 1)
                result[bar, 0] = float(harm_tension[idx])

            # Estabilidad tonal
            if tonal_stab:
                idx = min(bar, len(tonal_stab) - 1)
                result[bar, 1] = float(tonal_stab[idx])

            # Tonalidad: one-hot
            result[bar, 2 + tonic_pc] = 1.0

            # Modo
            result[bar, 14] = is_major

        return result

    except Exception:
        return None




def _load_external_vec(midi_path: 'Path') -> 'np.ndarray | None':
    """
    Busca un archivo .vec junto al MIDI (mismo nombre, extensión .vec)
    y lo carga como array numpy 1D.

    El vector se replica para todos los compases durante el preprocesado,
    añadiéndose al vector de condicionamiento como embedding global del MIDI.

    Formato esperado: array numpy guardado con np.save() → archivo .npy,
    o bien archivo de texto con valores separados por espacios/líneas.
    """
    import numpy as np

    vec_path = midi_path.with_suffix('.vec')
    if not vec_path.exists():
        return None
    try:
        # Intentar cargar como numpy binario primero
        try:
            vec = np.load(str(vec_path))
        except Exception:
            # Fallback: texto plano (valores separados por espacios o líneas)
            vec = np.loadtxt(str(vec_path), dtype=np.float32)
        vec = np.array(vec, dtype=np.float32).flatten()
        return vec
    except Exception:
        return None


def _prepare_one_midi(args_tuple):
    (midi_path, output_dir, resolution, window_bars,
     enrich, mscz2vec_path, enrich_external,
     active_roles, pitch_lo, pitch_hi) = args_tuple
    import numpy as np

    stem = midi_path.stem
    stats_partial = {r: 0 for r in ROLES}
    stats_partial['files_ok']      = 0
    stats_partial['files_skipped'] = 0
    stats_partial['total_windows'] = 0

    # Número de clases de pitch efectivo tras el recorte
    n_pitch = (pitch_hi - pitch_lo + 1) if pitch_lo is not None else PITCH_CLASSES

    try:
        mid = _load_midi(str(midi_path))
    except Exception as e:
        return stem, f"ERROR al cargar: {e}", None, stats_partial

    note_lists = _extract_note_lists(mid)
    if not note_lists:
        stats_partial['files_skipped'] = 1
        return stem, "sin notas — omitido", None, stats_partial

    assigner  = RoleAssigner()
    converter = PianoRollConverter(resolution=resolution, window_bars=window_bars)
    extractor = TensionExtractor()

    role_assignment = assigner.assign(mid)
    if not role_assignment:
        stats_partial['files_skipped'] = 1
        return stem, "sin asignación de roles — omitido", None, stats_partial

    tpb_raw    = _ticks_per_bar(mid)
    all_ticks  = max((n[1] for notes in note_lists.values() for n in notes), default=0)
    total_bars = max(1, int(all_ticks / tpb_raw) + 1)

    role_rolls  = {}
    roles_found = []
    for role, key in role_assignment.items():
        # Saltar roles deshabilitados
        if role not in active_roles:
            continue
        notes = note_lists.get(key, [])
        if not notes:
            continue
        roll = converter.notes_to_roll(notes, tpb_raw, total_bars)
        # Recortar eje de pitch si se especificó --pitch-range
        if pitch_lo is not None:
            roll = _crop_pitch(roll, pitch_lo, pitch_hi)
        role_rolls[role] = roll
        roles_found.append(role)
        stats_partial[role] = 1

    if not role_rolls:
        stats_partial['files_skipped'] = 1
        return stem, "no se pudo construir ningún piano roll — omitido", None, stats_partial

    role_windows = {}
    min_windows  = None
    for role, roll in role_rolls.items():
        windows = converter.roll_to_windows(roll)
        if windows.shape[0] == 0:
            continue
        role_windows[role] = windows
        min_windows = (windows.shape[0] if min_windows is None
                       else min(min_windows, windows.shape[0]))

    if min_windows is None or min_windows == 0:
        stats_partial['files_skipped'] = 1
        return stem, f"demasiado corto ({total_bars} compases) — omitido", None, stats_partial

    for role in role_windows:
        role_windows[role] = role_windows[role][:min_windows]

    tension_bars    = extractor.extract_bar_vectors(role_rolls, total_bars)
    mid_offset      = window_bars - 1   # tensión del compás OBJETIVO (último de la ventana)
    tension_windows = tension_bars[mid_offset: mid_offset + min_windows]
    if len(tension_windows) < min_windows:
        pad = np.zeros((min_windows - len(tension_windows),
                        TensionExtractor.TENSION_DIM), dtype=np.float32)
        tension_windows = np.concatenate([tension_windows, pad], axis=0)

    save_dict = {'tension': tension_windows}

    # Enriquecimiento opcional con mscz2vec
    enrich_ok = False
    if enrich:
        enrich_bars = _enrich_with_mscz2vec(str(midi_path), total_bars, mscz2vec_path)
        if enrich_bars is not None:
            # Combinar: [tensión básica (8D) | enriquecida (15D)] = 23D por compás
            tension_full = np.concatenate([tension_bars, enrich_bars], axis=1)
            tension_full_windows = tension_full[mid_offset: mid_offset + min_windows]
            if len(tension_full_windows) < min_windows:
                pad = np.zeros((min_windows - len(tension_full_windows),
                                ENRICHED_TENSION_DIM), dtype=np.float32)
                tension_full_windows = np.concatenate([tension_full_windows, pad], axis=0)
            save_dict['tension_enriched'] = tension_full_windows
            enrich_ok = True
    for role, windows in role_windows.items():
        save_dict[f'roll_{role}'] = windows

    meta = {
        'source': stem, 'resolution': resolution, 'window_bars': window_bars,
        'total_bars': total_bars, 'n_windows': min_windows,
        'roles': roles_found, 'tpb_raw': tpb_raw,
        'pitch_lo': pitch_lo if pitch_lo is not None else 0,
        'pitch_hi': pitch_hi if pitch_hi is not None else 127,
        'n_pitch':  n_pitch,
        'converter': 'v2',   # v2 = notes_to_roll corregido (ver cabecera)
    }
    save_dict['meta_json'] = np.array([json.dumps(meta)])
    out_path = Path(output_dir) / f"{stem}.npz"
    np.savez_compressed(_ensure_parent(str(out_path)), **save_dict)

    stats_partial['files_ok']      = 1
    stats_partial['total_windows'] = min_windows
    enrich_str = ' +enrich' if enrich_ok else (' enrich:FAIL' if enrich else '')

    # Enriquecimiento externo: cargar .vec junto al MIDI
    ext_vec_ok = False
    if enrich_external:
        ext_vec = _load_external_vec(midi_path)
        if ext_vec is not None:
            ext_dim = len(ext_vec)
            # Replicar el vector para todos los compases: (total_bars, ext_dim)
            ext_bars = np.tile(ext_vec, (total_bars, 1))
            # Ventanas del vector externo (mismo offset que la tensión)
            ext_windows = ext_bars[mid_offset: mid_offset + min_windows]
            if len(ext_windows) < min_windows:
                pad = np.zeros((min_windows - len(ext_windows), ext_dim), dtype=np.float32)
                ext_windows = np.concatenate([ext_windows, pad], axis=0)

            # Concatenar al vector de tensión ya disponible
            base_key = 'tension_enriched' if 'tension_enriched' in save_dict else 'tension'
            save_dict['tension_enriched'] = np.concatenate(
                [save_dict[base_key], ext_windows], axis=1)
            # Guardar dimensión del vec externo en meta para poder reconstruirla
            save_dict['ext_vec_dim'] = np.array([ext_dim], dtype=np.int32)
            ext_vec_ok = True
            enrich_str += f' +vec({ext_dim}D)'
        else:
            if enrich_external:
                enrich_str += ' vec:MISSING'
    return (stem,
            f"OK  ({total_bars} compases, {min_windows} ventanas, roles: {', '.join(roles_found)}){enrich_str}",
            True, stats_partial)


def cmd_prepare(args):
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor, as_completed

    input_dir  = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    resolution  = args.resolution
    window_bars = args.window_bars
    enrich      = getattr(args, 'enrich', False)
    mscz2vec_path = getattr(args, 'mscz2vec_path', None)
    enrich_external = getattr(args, 'enrich_external', False)

    # Roles activos (filtrar los deshabilitados)
    disabled    = set(getattr(args, 'disable_roles', None) or [])
    active_roles = [r for r in ROLES if r not in disabled]
    if disabled:
        print(f"[prepare] Roles deshabilitados : {', '.join(sorted(disabled))}")
        print(f"[prepare] Roles activos        : {', '.join(active_roles)}")

    # Rango de pitch
    pitch_n  = getattr(args, 'pitch_range', None)
    pr       = _pitch_range(pitch_n)
    pitch_lo = pr[0] if pr else None
    pitch_hi = pr[1] if pr else None
    if pr:
        n_pitch = pitch_hi - pitch_lo + 1
        print(f"[prepare] Rango de pitch       : {pitch_n} notas  "
              f"(MIDI {pitch_lo}–{pitch_hi}, n_pitch={n_pitch})")

    midi_files = sorted(list(input_dir.glob('*.mid')) + list(input_dir.glob('*.midi')))
    if not midi_files:
        print(f"[prepare] No se encontraron archivos MIDI en {input_dir}")
        sys.exit(1)

    if enrich:
        # Verificar disponibilidad de music21 y mscz2vec antes de empezar
        try:
            import music21
            enrich_available = True
        except ImportError:
            print("[prepare] ⚠  --enrich ignorado: music21 no está instalado.")
            print("           Instala con: pip install music21")
            enrich_available = False
            enrich = False

        if enrich_available and mscz2vec_path:
            if not Path(mscz2vec_path).exists():
                print(f"[prepare] ⚠  --mscz2vec-path '{mscz2vec_path}' no encontrado. "
                      f"Enriquecimiento desactivado.")
                enrich = False

        if enrich:
            print(f"[prepare] ✓  Enriquecimiento mscz2vec ACTIVO "
                  f"(tensión armónica + estabilidad tonal + tonalidad → {ENRICHED_TENSION_DIM}D)")
            print(f"[prepare]    Nota: el preprocesado será más lento (~5-30s por archivo)")

    if enrich_external:
        print(f"[prepare] ✓  Enriquecimiento externo ACTIVO "
              f"(buscando .vec junto a cada MIDI)")

    n_workers = min(multiprocessing.cpu_count(), len(midi_files))
    # Con enriquecimiento, limitar workers para no saturar music21
    if enrich:
        n_workers = min(n_workers, 4)

    print(f"[prepare] {len(midi_files)} archivos MIDI encontrados")
    print(f"[prepare] Resolución: {resolution} ticks/compás  |  Ventana: {window_bars} compases")
    print(f"[prepare] Paralelizando con {n_workers} procesos\n")

    stats = {r: 0 for r in ROLES}
    stats['files_ok'] = stats['files_skipped'] = stats['total_windows'] = 0

    task_args = [
        (midi_path, str(output_dir), resolution, window_bars,
         enrich, mscz2vec_path, enrich_external,
         active_roles, pitch_lo, pitch_hi)
        for midi_path in midi_files
    ]

    with ProcessPoolExecutor(max_workers=n_workers) as executor:
        futures = {executor.submit(_prepare_one_midi, a): a[0] for a in task_args}
        for future in futures:
            midi_path = futures[future]
            try:
                stem, msg, ok, partial = future.result()
            except Exception as e:
                print(f"  [{Path(midi_path).stem}] EXCEPCIÓN: {e}")
                stats['files_skipped'] += 1
                continue
            print(f"  [{stem}] {msg}")
            for role in ROLES:
                stats[role] += partial[role]
            stats['files_ok']      += partial['files_ok']
            stats['files_skipped'] += partial['files_skipped']
            stats['total_windows'] += partial['total_windows']

    print()
    print("═" * 60)
    print("  RESUMEN PREPARE")
    print("═" * 60)
    print(f"  Archivos procesados : {stats['files_ok']}")
    print(f"  Archivos omitidos   : {stats['files_skipped']}")
    print(f"  Ventanas totales    : {stats['total_windows']}")
    print("\n  Cobertura de roles:")
    for role in ROLES:
        print(f"    {role:<16} {stats[role]} archivos")
    print("═" * 60)

    if args.report:
        report_path = output_dir / 'prepare_report.json'
        with open(report_path, 'w', encoding='utf-8') as fh:
            json.dump({'input_dir': str(input_dir), 'midi_files': len(midi_files),
                       'resolution': resolution, 'window_bars': window_bars,
                       'stats': stats}, fh, indent=2, ensure_ascii=False)
        print(f"[prepare] Informe: {report_path}")


# ══════════════════════════════════════════════════════════════════════════════
#  DATASET
# ══════════════════════════════════════════════════════════════════════════════

class MidiRollDataset:
    """
    Cada muestra:
        'x'        : Tensor (N_ROLES, resolution, n_pitch)  — compás a difundir (target)
        'context'  : Tensor (N_ROLES, ctx_bars, resolution, n_pitch)  — contexto previo
        'tension'  : Tensor (TENSION_DIM,)
        'role_mask': Tensor (N_ROLES,) bool
    """
    def __init__(self, data_dir: str, roles: list = None, augment: bool = False):
        import numpy as np
        self.samples  = []
        self.roles    = roles or ROLES
        self.n_roles  = len(self.roles)
        self.augment  = augment
        self._cache   = {}
        self.n_pitch  = None   # se fija con el primer archivo válido

        npz_files = sorted(Path(data_dir).glob('*.npz'))
        if not npz_files:
            raise FileNotFoundError(f"No hay .npz en {data_dir}")

        for path in npz_files:
            try:
                data = dict(np.load(str(path), allow_pickle=True))
                meta = json.loads(str(data['meta_json'][0]))
                if meta.get('converter') != 'v2' and not getattr(self, '_warned', False):
                    self._warned = True
                    print("[dataset] ⚠  .npz preparados con diffusion_composer.py (contenido "
                          "comprimido ×4 en el tiempo): vuelve a ejecutar 'prepare' con este script.")
                if self.n_pitch is None:
                    self.n_pitch = meta.get('n_pitch', PITCH_CLASSES)
                for i in range(meta['n_windows']):
                    self.samples.append((str(path), i, meta))
                self._cache[str(path)] = data
            except Exception:
                continue

        if self.n_pitch is None:
            self.n_pitch = PITCH_CLASSES

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        import numpy as np
        import torch

        path, widx, meta = self.samples[idx]
        data = self._cache[path]

        resolution  = meta['resolution']
        window_bars = meta['window_bars']
        ctx_bars    = window_bars - 1

        x_parts   = []
        ctx_parts = []
        mask      = []

        for role in self.roles:
            key = f'roll_{role}'
            if key in data:
                window = data[key][widx]                  # (window_bars, resolution, n_pitch)
                x_parts.append(window[-1])                # último compás
                ctx_parts.append(window[:ctx_bars])       # compases de contexto
                mask.append(True)
            else:
                x_parts.append(np.zeros((resolution, self.n_pitch), dtype=np.float32))
                ctx_parts.append(np.zeros((ctx_bars, resolution, self.n_pitch), dtype=np.float32))
                mask.append(False)

        x       = torch.tensor(np.stack(x_parts,   axis=0))   # (N_ROLES, res, n_pitch)
        context = torch.tensor(np.stack(ctx_parts,  axis=0))   # (N_ROLES, ctx_bars, res, n_pitch)
        if 'tension_enriched' in data:
            tension = torch.tensor(data['tension_enriched'][widx])
        else:
            tension = torch.tensor(data['tension'][widx])
        role_mask = torch.tensor(mask, dtype=torch.bool)

        return {'x': x, 'context': context, 'tension': tension, 'role_mask': role_mask}


def _collate_fn(batch):
    import torch
    return {
        'x':         torch.stack([b['x']         for b in batch]),
        'context':   torch.stack([b['context']   for b in batch]),
        'tension':   torch.stack([b['tension']   for b in batch]),
        'role_mask': torch.stack([b['role_mask'] for b in batch]),
    }

# ══════════════════════════════════════════════════════════════════════════════
#  ARQUITECTURA v1: GENERACIÓN EN UN PASO POR DECISIONES (técnica Jeveration)
# ══════════════════════════════════════════════════════════════════════════════
#
#  Jeveration (arXiv 2611.24738) genera una imagen como UNA decisión conjunta
#  sobre códigos discretos en un solo forward. Aquí la «imagen» es el piano
#  roll multi-rol de un compás:
#
#    compás (R, res, pitch) ─ tokenizador VQ ─► N códigos discretos
#    generador θ:  (contexto, tensión, estilo, estado aleatorio ξ) ─► N códigos
#                  en un único forward (todas las posiciones en paralelo)
#
#  Entrenamiento en tres fases (cada una con su checkpoint):
#    0. tokenizer : VQ-VAE convolucional de un compás (BCE con pos_weight).
#    1. masked    : modelo enmascarado φ (estilo MaskGIT) sobre los códigos,
#                   condicionado en contexto/tensión/estilo. Aprende la
#                   distribución conjunta de códigos de un compás.
#    2. decision  : θ (inicializado desde φ) aprende a convertir un estado
#                   aleatorio ξ en un compás completo y coherente, por
#                   distribution matching (Di[M]O) contra φ con un modelo
#                   auxiliar ψ, y en el último tramo con la corrección guiada
#                   por confianza.
#
#  Diferencias deliberadas con el paper: no hay VLM congelado (no existe un
#  VLM preentrenado en música): θ, φ y ψ son transformers pequeños entrenados
#  desde cero; la cabeza de imagen de 8 capas con adaLN se sustituye por las
#  dos ramas lineales (codebook + wide) sobre el propio transformer.
# ══════════════════════════════════════════════════════════════════════════════

MODEL_VERSION = 'v1_jeveration'
RHO_DEFAULT   = 0.6    # prob. de enmascarar cada posición del estado ξ (paper: 0.6)
SIGMA_DEFAULT = 0.1    # ruido gaussiano sobre ξ (paper: 0.1)
CONTRAST_WEIGHT_DEFAULT = 0.1   # λ de la pérdida contrastiva de estilo (0 = sin ella)
CONTRAST_TEMP_DEFAULT   = 0.1   # temperatura τ de InfoNCE


def _code_grid(resolution: int, n_pitch: int, time_stride: int, pitch_stride: int):
    """(gt, gp, N): rejilla de códigos por compás (se rellena con ceros hasta múltiplo)."""
    gt = -(-resolution // time_stride)
    gp = -(-n_pitch    // pitch_stride)
    return gt, gp, gt * gp


def _build_jeveration(n_roles: int, resolution: int, n_pitch: int,
                      tension_dim: int, style_dim: int, ctx_bars: int,
                      codebook_size: int = 2048, code_dim: int = 64,
                      time_stride: int = 4, pitch_stride: int = 8,
                      base_ch: int = 64, d_model: int = 512,
                      n_layers: int = 8, n_heads: int = 8,
                      rho: float = RHO_DEFAULT, sigma: float = SIGMA_DEFAULT,
                      tok_dropout: float = 0.1, net_dropout: float = 0.0):
    """
    Construye el modelo completo (tokenizador + θ + φ [+ ψ en entrenamiento]).

    Un compás (n_roles, resolution, n_pitch) ↔ N = gt·gp códigos de un
    codebook de `codebook_size` entradas de dimensión `code_dim`.
    """
    import math
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    R, H, P = n_roles, resolution, n_pitch
    K, D    = codebook_size, code_dim
    ts, ps  = time_stride, pitch_stride
    gt, gp, N = _code_grid(H, P, ts, ps)
    Hp, Pp  = gt * ts, gp * ps
    T_DIM   = 128

    # ── Bloques convolucionales del tokenizador ───────────────────────────
    class _Res(nn.Module):
        def __init__(self, ch, drop=0.0):
            super().__init__()
            g = min(8, ch)
            self.n1 = nn.GroupNorm(g, ch)
            self.c1 = nn.Conv2d(ch, ch, 3, padding=1)
            self.n2 = nn.GroupNorm(g, ch)
            self.c2 = nn.Conv2d(ch, ch, 3, padding=1)
            self.drop = nn.Dropout2d(drop) if drop > 0 else nn.Identity()

        def forward(self, x):
            h = self.c1(F.silu(self.n1(x)))
            h = self.c2(self.drop(F.silu(self.n2(h))))
            return x + h

    # ── Cuantizador vectorial (coseno, EMA, reinicio de códigos muertos) ──
    class _VQ(nn.Module):
        def __init__(self):
            super().__init__()
            self.decay = 0.99
            self.register_buffer('embed', F.normalize(torch.randn(K, D), dim=-1))
            self.register_buffer('ema_count', torch.ones(K))
            self.register_buffer('ema_sum', self.embed.clone())
            self.register_buffer('initted', torch.zeros(()))

        def codebook(self):
            return F.normalize(self.embed, dim=-1)

        def _flat(self, z):
            return F.normalize(z.permute(0, 2, 3, 1).reshape(-1, D).float(), dim=-1)

        def assign(self, z):
            """z (B, D, gt, gp) → códigos (B, N) sin actualizar nada."""
            flat = self._flat(z)
            return (flat @ self.codebook().t()).argmax(1).view(z.size(0), -1)

        def lookup(self, codes):
            """códigos (B, N) → z_q (B, D, gt, gp)."""
            z = self.codebook()[codes]
            return z.view(codes.size(0), gt, gp, D).permute(0, 3, 1, 2).contiguous()

        def forward(self, z):
            B    = z.size(0)
            flat = self._flat(z)
            if self.training and float(self.initted) == 0.0:
                with torch.no_grad():
                    idx = torch.randint(0, flat.size(0), (K,), device=flat.device)
                    self.embed.copy_(flat[idx])
                    self.ema_sum.copy_(self.embed)
                    self.ema_count.fill_(1.0)
                    self.initted.fill_(1.0)
            cb    = self.codebook()
            codes = (flat @ cb.t()).argmax(1)
            q     = cb[codes]
            onehot_mean = torch.bincount(codes, minlength=K).float() / codes.numel()
            ppl = torch.exp(-(onehot_mean * torch.log(onehot_mean + 1e-10)).sum())
            if self.training:
                with torch.no_grad():
                    onehot = F.one_hot(codes, K).float()
                    self.ema_count.mul_(self.decay).add_(onehot.sum(0), alpha=1 - self.decay)
                    self.ema_sum.mul_(self.decay).add_(onehot.t() @ flat, alpha=1 - self.decay)
                    self.embed.copy_(self.ema_sum / self.ema_count.clamp(min=1e-5).unsqueeze(1))
                    dead = self.ema_count < 0.03
                    n_dead = int(dead.sum())
                    if n_dead > 0:
                        idx = torch.randint(0, flat.size(0), (n_dead,), device=flat.device)
                        self.embed[dead]     = flat[idx]
                        self.ema_sum[dead]   = flat[idx]
                        self.ema_count[dead] = 1.0
            commit = ((flat - q.detach()) ** 2).sum(-1).mean()
            zq = flat + (q - flat).detach()                      # straight-through
            zq = zq.view(B, gt, gp, D).permute(0, 3, 1, 2).contiguous()
            return zq, codes.view(B, -1), commit, ppl

    # ── Tokenizador de compás: (R, H, P) ↔ N códigos ──────────────────────
    class _Tokenizer(nn.Module):
        def __init__(self):
            super().__init__()
            c = base_ch
            self.enc = nn.Sequential(
                nn.Conv2d(R, c, 3, padding=1), _Res(c), _Res(c),
                nn.Conv2d(c, c * 2, (ts, ps), stride=(ts, ps)), nn.SiLU(),
                _Res(c * 2), nn.GroupNorm(min(8, c * 2), c * 2), nn.SiLU(),
                nn.Conv2d(c * 2, D, 1))
            self.vq = _VQ()
            self.dec = nn.Sequential(
                nn.Conv2d(D, c * 2, 3, padding=1), _Res(c * 2, tok_dropout),
                nn.ConvTranspose2d(c * 2, c, (ts, ps), stride=(ts, ps)), nn.SiLU(),
                _Res(c, tok_dropout), _Res(c),
                nn.GroupNorm(min(8, c), c), nn.SiLU(),
                nn.Conv2d(c, R, 3, padding=1))

        def _pad(self, x):
            return F.pad(x, (0, Pp - P, 0, Hp - H))

        def forward(self, x):
            """x (B, R, H, P) → logits (B, R, H, P), commit, perplejidad, códigos."""
            z = self.enc(self._pad(x))
            zq, codes, commit, ppl = self.vq(z)
            return self.dec(zq)[:, :, :H, :P], commit, ppl, codes

        @torch.no_grad()
        def encode(self, x):
            return self.vq.assign(self.enc(self._pad(x)))

        def decode_codes(self, codes):
            return self.dec(self.vq.lookup(codes))[:, :, :H, :P]

    # ── Transformer de decisiones (θ, φ y ψ comparten arquitectura) ───────
    class _Block(nn.Module):
        def __init__(self, d, h, ff, drop):
            super().__init__()
            self.h, self.drop = h, drop
            self.n1   = nn.LayerNorm(d)
            self.qkv  = nn.Linear(d, 3 * d)
            self.proj = nn.Linear(d, d)
            self.n2   = nn.LayerNorm(d)
            self.mlp  = nn.Sequential(nn.Linear(d, ff * d), nn.GELU(), nn.Linear(ff * d, d))

        def forward(self, x, kmask):
            b, l, d = x.shape
            q, k, v = self.qkv(self.n1(x)).view(b, l, 3, self.h, d // self.h).permute(2, 0, 3, 1, 4)
            a = F.scaled_dot_product_attention(
                q, k, v, attn_mask=kmask,
                dropout_p=self.drop if self.training else 0.0)
            x = x + self.proj(a.transpose(1, 2).reshape(b, l, d))
            return x + self.mlp(self.n2(x))

    def _sin(t, dim=T_DIM):
        half  = dim // 2
        freqs = torch.exp(-math.log(10000.0) * torch.arange(half, device=t.device,
                                                            dtype=torch.float32) / half)
        ang = t.float()[:, None] * freqs[None]
        return torch.cat([torch.sin(ang), torch.cos(ang)], dim=-1)

    class _Net(nn.Module):
        """
        Una pasada: [3 tokens de condición | compases de contexto (C·N) |
        N tokens de decisión] → logits (B, N, K) de cada posición del compás.

        Los tokens de decisión se inicializan desde el estado ξ (θ) o desde
        los códigos visibles + máscara (φ, ψ). Atención bidireccional total;
        el contexto puede ocultarse con `ctx_keep` (dropout de contexto, CFG).
        """
        def __init__(self):
            super().__init__()
            d = d_model
            self.z_in     = nn.Linear(D, d)
            self.pos_dec  = nn.Parameter(torch.randn(N, d) * 0.02)
            self.pos_ctx  = nn.Parameter(torch.randn(N, d) * 0.02)
            self.bar_emb  = nn.Parameter(torch.randn(ctx_bars, d) * 0.02)
            self.mask_emb = nn.Parameter(torch.randn(D) * 0.02)
            self.t_mlp    = nn.Sequential(nn.Linear(T_DIM, d), nn.SiLU(), nn.Linear(d, d))
            self.ten_in   = nn.Linear(tension_dim, d)
            self.role_in  = nn.Linear(R, d)
            # LayerNorm de entrada y de salida: el vector de estilo no puede saturar
            # (con Tanh sin normalizar, z_style acababa fijo en ±1 para toda la música)
            self.style_enc = nn.Sequential(
                nn.LayerNorm(ctx_bars * 2 * D),
                nn.Linear(ctx_bars * 2 * D, 256), nn.GELU(),
                nn.Linear(256, style_dim),
                nn.LayerNorm(style_dim, elementwise_affine=False))
            self.style_in = nn.Linear(style_dim, d)
            self.blocks   = nn.ModuleList(
                [_Block(d, n_heads, 4, net_dropout) for _ in range(n_layers)])
            self.norm      = nn.LayerNorm(d)
            self.out       = nn.Linear(d, D)
            self.code_head = nn.Linear(D, K)      # clasificador inicializado con el codebook
            self.code_wide = nn.Linear(d, K)      # rama ancha, inicializada a cero
            nn.init.zeros_(self.code_head.bias)
            nn.init.zeros_(self.code_wide.weight)
            nn.init.zeros_(self.code_wide.bias)
            self.register_buffer('cb', torch.zeros(K, D))

        def set_codebook(self, cb_std, init_head=False):
            with torch.no_grad():
                self.cb.copy_(cb_std)
                if init_head:
                    self.code_head.weight.copy_(cb_std)

        def style_from_codes(self, ctx_codes):
            """ctx_codes (B, C, N) → z_style (B, style_dim)."""
            e = self.cb[ctx_codes]                                   # (B, C, N, D)
            f = torch.cat([e.mean(2), e.std(2, unbiased=False)], -1)  # (B, C, 2D)
            return self.style_enc(f.reshape(f.size(0), -1))

        def embed_state(self, codes, masked):
            """códigos (B, N) + máscara bool → estado (B, N, D) (φ, ψ)."""
            return torch.where(masked.unsqueeze(-1),
                               self.mask_emb.view(1, 1, -1).expand(*codes.shape, -1),
                               self.cb[codes])

        def forward(self, ctx_codes, tension, role_mask, state, t,
                    ctx_keep=None, style=None):
            B = state.size(0)
            if style is None:
                style = self.style_from_codes(ctx_codes)
            cond = torch.stack([self.ten_in(tension.float()),
                                self.style_in(style.float()),
                                self.role_in(role_mask.float())], 1)       # (B, 3, d)
            e   = self.z_in(self.cb[ctx_codes]) + self.pos_ctx[None, None] \
                  + self.bar_emb[None, :, None]
            ctx = e.reshape(B, -1, e.size(-1))
            dec = self.z_in(state.float()) + self.pos_dec + self.t_mlp(_sin(t))[:, None]
            x   = torch.cat([cond.to(dec.dtype), ctx.to(dec.dtype), dec], 1)
            mask = None
            if ctx_keep is not None and not bool(ctx_keep.all()):
                keep = torch.ones(B, x.size(1), dtype=torch.bool, device=x.device)
                keep[:, 3:3 + ctx.size(1)] = ctx_keep[:, None]
                mask = keep[:, None, None, :]
            for blk in self.blocks:
                x = blk(x, mask)
            h = self.norm(x[:, -N:])
            return (self.code_head(self.out(h)) + self.code_wide(h)).float()

    # ── Modelo completo ───────────────────────────────────────────────────
    class _JeverationComposer(nn.Module):
        """
        tok     : tokenizador VQ de compás (congelado tras la fase 0)
        masked  : φ, modelo enmascarado (congelado tras la fase 1)
        net     : θ, generador de un paso (fase 2)
        aux     : ψ, solo en entrenamiento de la fase 2
        """
        def __init__(self):
            super().__init__()
            self.tok    = _Tokenizer()
            self.net    = _Net()
            self.masked = _Net()
            self.aux    = None
            self.n_codes, self.K, self.D = N, K, D
            self.rho, self.sigma = rho, sigma
            self.ctx_bars = ctx_bars

        # ── utilidades ────────────────────────────────────────────────────
        def nets(self):
            return [n for n in (self.net, self.masked, self.aux) if n is not None]

        def set_codebook(self, init_heads=False):
            """Codebook del tokenizador → buffer estandarizado de los transformers."""
            cb   = self.tok.vq.codebook().detach().float()
            cbs  = (cb - cb.mean(0, keepdim=True)) / cb.std(0, keepdim=True).clamp(min=1e-6)
            for n in self.nets():
                n.set_codebook(cbs, init_head=init_heads)

        @torch.no_grad()
        def encode_bars(self, x, chunk=256):
            """(B, R, H, P) → códigos (B, N)."""
            outs = [self.tok.encode(x[i:i + chunk]) for i in range(0, x.size(0), chunk)]
            return torch.cat(outs, 0)

        @torch.no_grad()
        def decode(self, codes, chunk=256):
            """códigos (B, N) → piano roll probabilístico (B, R, H, P) en [0,1]."""
            outs = [torch.sigmoid(self.tok.decode_codes(codes[i:i + chunk]))
                    for i in range(0, codes.size(0), chunk)]
            return torch.cat(outs, 0)

        def random_state(self, B, generator=None, rho_=None, sigma_=None):
            """Estado aleatorio compartido ξ: (B, N, D) y fracción enmascarada (B,)."""
            rho_   = self.rho   if rho_   is None else rho_
            sigma_ = self.sigma if sigma_ is None else sigma_
            dev    = self.net.cb.device
            masked = torch.rand(B, N, generator=generator, device=dev) < rho_
            codes  = torch.randint(0, K, (B, N), generator=generator, device=dev)
            state  = torch.where(masked.unsqueeze(-1),
                                 self.net.mask_emb.view(1, 1, -1).float().expand(B, N, -1),
                                 self.net.cb[codes])
            state  = math.sqrt(1 - sigma_ ** 2) * state + sigma_ * torch.randn(
                state.shape, generator=generator, device=dev)
            return state, masked.float().mean(1)

        @staticmethod
        def _draw(logits, temperature=1.0, generator=None):
            if temperature <= 0:
                return logits.argmax(-1)
            p = torch.softmax(logits.float() / temperature, -1)
            B, n, k = p.shape
            return torch.multinomial(p.reshape(-1, k), 1, generator=generator).view(B, n)

        # ── generación en un paso (θ) ─────────────────────────────────────
        @torch.no_grad()
        def sample_codes(self, ctx_codes, tension, role_mask, style=None,
                         temperature=1.0, generator=None):
            """UNA decisión conjunta: ξ → un forward → N códigos en paralelo."""
            state, t = self.random_state(ctx_codes.size(0), generator)
            logits   = self.net(ctx_codes, tension, role_mask, state, t, None, style)
            return self._draw(logits, temperature, generator), logits

        # ── modelo enmascarado (φ, ψ) ─────────────────────────────────────
        def masked_logits(self, net, ctx_codes, tension, role_mask, codes, mask,
                          ctx_keep=None, style=None):
            state = net.embed_state(codes, mask)
            t     = mask.float().mean(1)
            return net(ctx_codes, tension, role_mask, state, t, ctx_keep, style)

        @torch.no_grad()
        def maskgit_complete(self, ctx_codes, tension, role_mask, codes, mask,
                             steps=8, cfg=1.0, temperature=1.0, style=None,
                             generator=None, net=None):
            """
            Completa las posiciones con mask=True con el modelo enmascarado
            (φ por defecto) en `steps` rondas MaskGIT; cfg > 1 guía hacia el
            contexto (sin contexto = rama incondicional).
            """
            net   = net if net is not None else self.masked
            codes = codes.clone()
            mask  = mask.clone()
            n0    = mask.sum(1).float()
            B     = codes.size(0)
            nokeep = torch.zeros(B, dtype=torch.bool, device=codes.device)
            for s in range(max(steps, 1)):
                if not bool(mask.any()):
                    break
                lg = self.masked_logits(net, ctx_codes, tension, role_mask, codes, mask,
                                        None, style)
                if cfg != 1.0:
                    lu = self.masked_logits(net, ctx_codes, tension, role_mask, codes, mask,
                                            nokeep, style)
                    lg = lu + cfg * (lg - lu)
                probs   = torch.softmax(lg / max(temperature, 1e-4), -1)
                sampled = self._draw(lg, temperature, generator)
                conf    = probs.gather(-1, sampled.unsqueeze(-1)).squeeze(-1)
                conf    = conf.masked_fill(~mask, -1.0)
                n_cur   = mask.sum(1)
                remain  = torch.floor(n0 * math.cos(math.pi / 2 * (s + 1) / max(steps, 1))).long()
                n_fill  = (n_cur - remain).clamp(min=0)
                rank    = conf.argsort(1, descending=True).argsort(1)
                fill    = mask & (rank < n_fill.unsqueeze(1))
                codes   = torch.where(fill, sampled, codes)
                mask    = mask & ~fill
            if bool(mask.any()):             # seguridad: completar lo que quede
                lg = self.masked_logits(net, ctx_codes, tension, role_mask, codes, mask, None, style)
                codes = torch.where(mask, self._draw(lg, temperature, generator), codes)
            return codes

        @torch.no_grad()
        def score_codes(self, ctx_codes, tension, role_mask, codes, style=None,
                        rounds=2, generator=None):
            """
            Juez φ: log-verosimilitud pseudo-condicional media de los códigos
            (más alto = las posiciones encajan mejor entre sí). → (B,)
            """
            B   = codes.size(0)
            tot = torch.zeros(B, device=codes.device)
            for _ in range(rounds):
                mask = self._rand_mask(B, torch.full((B,), 0.5, device=codes.device), generator)
                lg   = self.masked_logits(self.masked, ctx_codes, tension, role_mask,
                                          codes, mask, None, style)
                lp   = torch.log_softmax(lg, -1).gather(-1, codes.unsqueeze(-1)).squeeze(-1)
                tot += (lp * mask).sum(1) / mask.sum(1).clamp(min=1)
            return tot / rounds

        # ── pérdidas de entrenamiento ─────────────────────────────────────
        @staticmethod
        def _rand_mask(B, ratio, generator=None):
            dev  = ratio.device
            n    = torch.ceil(ratio * N).clamp(1, N).long()
            rank = torch.rand(B, N, generator=generator, device=dev).argsort(1).argsort(1)
            return rank < n.unsqueeze(1)

        def masked_ce(self, net, ctx_codes, tension, role_mask, codes, mask, ctx_keep=None):
            lg  = self.masked_logits(net, ctx_codes, tension, role_mask, codes, mask, ctx_keep)
            lm  = lg[mask]
            tg  = codes[mask]
            ce  = F.cross_entropy(lm, tg)
            acc = (lm.argmax(-1) == tg).float().mean()
            return ce, acc

        def loss_masked(self, ctx_codes, tension, role_mask, codes, ctx_drop=0.2):
            """Fase 1 (Ec. 5): predecir los códigos ocultos desde los visibles."""
            B     = codes.size(0)
            ratio = torch.cos(torch.rand(B, device=codes.device) * math.pi / 2)
            mask  = self._rand_mask(B, ratio)
            keep  = torch.rand(B, device=codes.device) >= ctx_drop
            return self.masked_ce(self.masked, ctx_codes, tension, role_mask, codes, mask, keep)

        def decision_losses(self, ctx_codes, tension, role_mask, use_corr=False,
                            lam=1.0, corr_frac=0.5, corr_rounds=4, cfg=3.0):
            """
            Fase 2: devuelve (pérdida de θ, muestras ĉ, métricas).
              L_DM  (Ec. 6): E[ sg(p_ψ − p_φ)ᵀ ℓ_θ ] sobre posiciones re-enmascaradas.
              L_corr (Ec. 7): CE de θ contra la compleción de φ en el 50 % de
                              posiciones de menor confianza (solo con use_corr).
            """
            B, dev = ctx_codes.size(0), ctx_codes.device
            state, t = self.random_state(B)
            logits   = self.net(ctx_codes, tension, role_mask, state, t)       # (B, N, K)
            with torch.no_grad():
                probs = torch.softmax(logits, -1)
                chat  = torch.multinomial(probs.reshape(-1, K), 1).view(B, N)
                ratio = torch.rand(B, device=dev)
                M     = self._rand_mask(B, ratio)
                p_phi = torch.softmax(self.masked_logits(self.masked, ctx_codes, tension,
                                                         role_mask, chat, M), -1)
                p_psi = torch.softmax(self.masked_logits(self.aux, ctx_codes, tension,
                                                         role_mask, chat, M), -1)
                diff  = p_psi - p_phi
            mf    = M.float()
            l_dm  = (((diff * logits).sum(-1)) * mf).sum() / mf.sum().clamp(min=1)
            loss  = l_dm
            met   = {'dm': float(l_dm.detach()), 'corr': 0.0,
                     'ent': float(-(probs * torch.log(probs + 1e-10)).sum(-1).mean())}
            if use_corr:
                sel = torch.rand(B, device=dev) < corr_frac
                if bool(sel.any()):
                    with torch.no_grad():
                        conf = probs.gather(-1, chat.unsqueeze(-1)).squeeze(-1)
                        rank = conf.argsort(1).argsort(1)
                        Rm   = rank < (N // 2)                      # las de menor confianza
                        c_ref = self.maskgit_complete(
                            ctx_codes[sel], tension[sel], role_mask[sel], chat[sel], Rm[sel],
                            steps=corr_rounds, cfg=cfg, net=self.masked)
                    l_corr = F.cross_entropy(logits[sel][Rm[sel]], c_ref[Rm[sel]])
                    loss   = loss + lam * l_corr
                    met['corr'] = float(l_corr.detach())
            return loss, chat.detach(), met

        def aux_loss(self, ctx_codes, tension, role_mask, chat):
            """ψ sigue a θ: misma pérdida enmascarada (Ec. 5) sobre las muestras de θ."""
            B     = chat.size(0)
            ratio = torch.cos(torch.rand(B, device=chat.device) * math.pi / 2)
            mask  = self._rand_mask(B, ratio)
            keep  = torch.ones(B, dtype=torch.bool, device=chat.device)
            return self.masked_ce(self.aux, ctx_codes, tension, role_mask, chat, mask, keep)

        @torch.no_grad()
        def decision_eval(self, ctx_codes, tension, role_mask, real_codes):
            """
            Métrica de validación de θ (no hay verosimilitud directa): CE del
            juez φ sobre muestras de θ frente a su CE sobre códigos reales.
            Si θ es fiel, ambas coinciden; ≪ real = colapso, ≫ real = incoherente.
            """
            B, dev = real_codes.size(0), real_codes.device
            chat, lg = self.sample_codes(ctx_codes, tension, role_mask)
            mask = self._rand_mask(B, torch.full((B,), 0.5, device=dev))
            ce_s, _ = self.masked_ce(self.masked, ctx_codes, tension, role_mask, chat, mask)
            ce_r, _ = self.masked_ce(self.masked, ctx_codes, tension, role_mask, real_codes, mask)
            pr = torch.softmax(lg, -1)
            ent = -(pr * torch.log(pr + 1e-10)).sum(-1).mean()
            return float(ce_s), float(ce_r), float(ent)

    return _JeverationComposer()


def _build_from_cfg(cfg: dict):
    """Reconstruye el modelo desde model_config.json."""
    return _build_jeveration(
        n_roles       = cfg['n_roles'],
        resolution    = cfg['resolution'],
        n_pitch       = cfg.get('n_pitch', 128),
        tension_dim   = cfg['tension_dim'],
        style_dim     = cfg['style_dim'],
        ctx_bars      = cfg['window_bars'] - 1,
        codebook_size = cfg['codebook_size'],
        code_dim      = cfg['code_dim'],
        time_stride   = cfg['time_stride'],
        pitch_stride  = cfg['pitch_stride'],
        base_ch       = cfg['base_channels'],
        d_model       = cfg['d_model'],
        n_layers      = cfg['layers'],
        n_heads       = cfg['heads'],
        rho           = cfg.get('rho', RHO_DEFAULT),
        sigma         = cfg.get('sigma', SIGMA_DEFAULT),
        tok_dropout   = cfg.get('decoder_dropout', 0.1),
    )


# ══════════════════════════════════════════════════════════════════════════════
#  DATASET TOKENIZADO
# ══════════════════════════════════════════════════════════════════════════════

class CodeDataset:
    """
    Las mismas ventanas que MidiRollDataset, pero con los compases ya
    convertidos a códigos por el tokenizador (congelado). Cada compás se
    tokeniza UNA vez aunque aparezca en varias ventanas solapadas.

    Cada muestra:
        'ctx'       : LongTensor (ctx_bars, N)  — códigos de los compases de contexto
        'codes'     : LongTensor (N,)           — códigos del compás objetivo
        'tension'   : Tensor (TENSION_DIM,)
        'role_mask' : Tensor (N_ROLES,) bool
        'ctx2'      : LongTensor (ctx_bars, N)  — otro contexto de la MISMA obra
        'file_id'   : int  — identifica la obra (para excluir falsos negativos)
        'has_pair'  : bool — False si la obra es demasiado corta para tener pareja
    """
    def __init__(self, base: 'MidiRollDataset', model, device, chunk: int = 128):
        import numpy as np
        import torch

        self.base    = base
        self.samples = base.samples
        self.roles   = base.roles
        self.codes   = {}
        self.file_ids = {p: i for i, p in enumerate(base._cache)}
        self.min_gap  = None          # distancia mínima (compases) entre ctx y ctx2
        self.fixed_pairs = set()      # índices con pareja determinista (validación)
        n_files      = len(base._cache)
        model.eval()
        for fi, (path, data) in enumerate(base._cache.items()):
            meta = json.loads(str(data['meta_json'][0]))
            W    = meta['window_bars']
            bars = None
            for ri, role in enumerate(self.roles):
                key = f'roll_{role}'
                if key not in data:
                    continue
                win = data[key]                                  # (n_win, W, res, P)
                seq = np.concatenate([win[:, 0], win[-1, 1:]], axis=0)   # (n_win+W-1, res, P)
                if bars is None:
                    bars = np.zeros((seq.shape[0], len(self.roles)) + seq.shape[1:],
                                    dtype=np.float32)
                bars[:, ri] = seq
            if bars is None:
                continue
            outs = []
            for i in range(0, bars.shape[0], chunk):
                xb = torch.from_numpy(bars[i:i + chunk]).to(device)
                outs.append(model.encode_bars(xb).cpu().numpy().astype(np.int32))
            self.codes[path] = np.concatenate(outs, axis=0)      # (n_bars_seq, N)
            if (fi + 1) % 200 == 0 or fi + 1 == n_files:
                print(f"\r[train] Tokenizando corpus: {fi + 1}/{n_files} ficheros",
                      end='', flush=True)
        print()

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        import numpy as np
        import torch
        path, widx, meta = self.samples[idx]
        data  = self.base._cache[path]
        C     = meta['window_bars'] - 1
        codes = self.codes[path]
        ctx   = torch.from_numpy(codes[widx:widx + C].astype(np.int64))
        tgt   = torch.from_numpy(codes[widx + C].astype(np.int64))
        if 'tension_enriched' in data:
            tension = torch.tensor(data['tension_enriched'][widx])
        else:
            tension = torch.tensor(data['tension'][widx])
        rm = torch.tensor([f'roll_{r}' in data for r in self.roles], dtype=torch.bool)
        # pareja: ventana de contexto de la misma obra que no se solape con ctx
        n_win = meta['n_windows']
        gap   = max(C, self.min_gap or C)
        valid = [(0, widx - gap + 1), (widx + gap, n_win)]
        valid = [(a, max(a, b)) for a, b in valid]
        total = sum(b - a for a, b in valid)
        if total == 0:
            ctx2, has_pair = ctx, False
        else:
            if idx in self.fixed_pairs:                 # val: siempre la misma
                k = (idx * 7919) % total
            else:
                k = int(torch.randint(total, (1,)))
            first = valid[0][1] - valid[0][0]
            j = valid[0][0] + k if k < first else valid[1][0] + k - first
            ctx2, has_pair = torch.from_numpy(codes[j:j + C].astype(np.int64)), True
        return {'ctx': ctx, 'codes': tgt, 'tension': tension, 'role_mask': rm,
                'ctx2': ctx2, 'file_id': torch.tensor(self.file_ids[path]),
                'has_pair': torch.tensor(has_pair)}


def _collate_codes(batch):
    import torch
    return {k: torch.stack([b[k] for b in batch]) for k in batch[0]}


def _contrastive_loss(za, zb, file_id, tau=0.1):
    """
    InfoNCE simétrica: za[i] y zb[i] son dos fragmentos de la misma obra. Las
    demás filas del batch son negativos, salvo las de la misma obra, que se
    excluyen. Devuelve (pérdida, acierto de pareja, nº de filas con negativos).
    """
    import torch
    import torch.nn.functional as F
    za  = F.normalize(za.float(), dim=-1)
    zb  = F.normalize(zb.float(), dim=-1)
    sim = za @ zb.t() / tau
    same = file_id[:, None] == file_id[None, :]
    eye  = torch.eye(len(za), dtype=torch.bool, device=za.device)
    sim  = sim.masked_fill(same & ~eye, float('-inf'))
    use  = (~same).any(1)                    # filas con algún negativo real
    n    = int(use.sum())
    if n == 0:
        return za.sum() * 0.0, 0.0, 0
    y    = torch.arange(len(za), device=za.device)
    loss = (F.cross_entropy(sim[use], y[use]) + F.cross_entropy(sim.t()[use], y[use])) / 2
    acc  = float((sim.argmax(1)[use] == y[use]).float().mean())
    return loss, acc, n


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRENADOR (una instancia por fase)
# ══════════════════════════════════════════════════════════════════════════════

def _fmt_time(seconds: float) -> str:
    """Formatea segundos como string legible: 1h 23m 45s / 4m 12s / 38s."""
    s = int(seconds)
    if s >= 3600:
        return f"{s//3600}h {(s%3600)//60}m {s%60:02d}s"
    if s >= 60:
        return f"{s//60}m {s%60:02d}s"
    return f"{s}s"


def _amp_context(device: str):
    """bfloat16 en CUDA si la GPU lo soporta; sin autocast en CPU."""
    import contextlib
    import torch
    if device == 'cuda' and torch.cuda.is_bf16_supported():
        return torch.autocast(device_type='cuda', dtype=torch.bfloat16)
    return contextlib.nullcontext()


class PhaseTrainer:
    """
    Bucle genérico por épocas: validación, early stopping, checkpoint reanudable,
    mejor modelo y último modelo.

    modules      dict nombre → nn.Module (todo lo que se guarda en el checkpoint)
    best_names   subconjunto de `modules` que se guarda en *_best.pt / *_last.pt
    train_mods   módulos que pasan a train() durante el entrenamiento (el resto
                 queda en eval: tokenizador y φ congelados)
    run_batch    f(batch, training, epoch) → dict de métricas (floats); en modo
                 entrenamiento hace el backward y el paso del optimizador.
                 La clave 'loss' de validación decide el mejor modelo.
    """
    HISTORY_NAME = 'history.json'

    def __init__(self, phase, model_dir: Path, modules: dict, best_names: list,
                 train_mods: list, optimizers: list, run_batch,
                 patience: int = 50, resume: bool = False):
        self.phase, self.model_dir = phase, model_dir
        self.modules, self.best_names = modules, best_names
        self.train_mods, self.optimizers = train_mods, optimizers
        self.run_batch, self.patience, self.resume = run_batch, patience, resume
        self.history       = {'train': [], 'val': []}
        self.best_val      = float('inf')
        self.no_improve    = 0
        self.start_epoch   = 0
        self.finished      = False

    # ── ficheros ──────────────────────────────────────────────────────────
    def _p(self, suffix):
        return self.model_dir / f'{self.phase}_{suffix}.pt'

    def _state(self, names):
        return {n: self.modules[n].state_dict() for n in names}

    def _save_history(self):
        import os
        path = self.model_dir / self.HISTORY_NAME
        allh = {}
        if path.exists():
            try:
                with open(path) as f:
                    allh = json.load(f)
            except Exception:
                allh = {}
        allh[self.phase] = self.history
        with open(_ensure_parent(path), 'w') as f:
            json.dump(allh, f, indent=2)

    def save(self, epoch, is_best):
        import torch
        torch.save(self._state(self.best_names), _ensure_parent(self._p('last')))
        if is_best:
            torch.save(self._state(self.best_names), _ensure_parent(self._p('best')))
        ck = {
            'epoch': epoch, 'modules': self._state(list(self.modules)),
            'optimizers': [o.state_dict() for o in self.optimizers],
            'best_val': self.best_val, 'no_improve': self.no_improve,
            'history': self.history, 'finished': self.finished,
        }
        torch.save(ck, _ensure_parent(self._p('checkpoint')))
        self._save_history()

    def load(self):
        import torch
        path = self._p('checkpoint')
        if not path.exists():
            print(f"[train] ({self.phase}) Entrenando desde cero.")
            return
        ck = torch.load(path, map_location='cpu')
        for n, m in self.modules.items():
            m.load_state_dict(ck['modules'][n])
        for o, st in zip(self.optimizers, ck['optimizers']):
            o.load_state_dict(st)
        self.best_val    = ck['best_val']
        self.no_improve  = ck['no_improve']
        self.history     = ck['history']
        self.start_epoch = ck['epoch'] + 1
        self.finished    = ck.get('finished', False)
        print(f"[train] ({self.phase}) Reanudando desde época {self.start_epoch}  "
              f"(mejor val={self.best_val:.4f})")

    # ── una época ─────────────────────────────────────────────────────────
    def _run_epoch(self, loader, training, epoch, n_epochs):
        import math, time, torch
        for m in self.modules.values():
            m.eval()
        if training:
            for m in self.train_mods:
                m.train()
        sums, n_batches = {}, 0
        n_total = (len(loader.dataset) // max(loader.batch_size, 1) + 1
                   if hasattr(loader, 'dataset') and hasattr(loader, 'batch_size') else None)
        batch_times = []
        tag = 'train' if training else 'val  '
        ctx = torch.enable_grad() if training else torch.no_grad()
        with ctx:
            for batch in loader:
                t0 = time.time()
                met = self.run_batch(batch, training, epoch)
                if met is None or math.isnan(met.get('loss', 0.0)):
                    continue
                for k, v in met.items():
                    sums[k] = sums.get(k, 0.0) + v
                n_batches += 1
                batch_times.append(time.time() - t0)
                if len(batch_times) > 20:
                    batch_times.pop(0)
                if n_total:
                    filled = int(n_batches / n_total * 18)
                    prog   = f"[{'█' * filled}{'░' * (18 - filled)}] {n_batches}/{n_total}"
                    eta    = f"  ~{_fmt_time(sum(batch_times)/len(batch_times) * (n_total - n_batches))}"
                else:
                    prog, eta = f"batch {n_batches}", ''
                shown = '  '.join(f"{k}={sums[k]/n_batches:.4f}" for k in list(sums)[:5])
                print(f"\r  [{tag}] ep {epoch+1}/{n_epochs}  {prog}  {shown}{eta}   ",
                      end='', flush=True)
        print(' ' * 140, end='\r')
        n = max(n_batches, 1)
        return {k: v / n for k, v in sums.items()}

    def train(self, train_loader, val_loader, n_epochs):
        import time, torch
        self.model_dir.mkdir(parents=True, exist_ok=True)
        if self.resume:
            self.load()
            if self.finished:
                print(f"[train] ({self.phase}) Fase ya completada — se omite.")
                return
        scheds = [torch.optim.lr_scheduler.CosineAnnealingLR(o, T_max=max(n_epochs, 1), eta_min=1e-7)
                  for o in self.optimizers]
        for _ in range(self.start_epoch):
            for s in scheds:
                s.step()

        print(f"\n{'═'*64}")
        print(f"  JEVERATION COMPOSER — fase «{self.phase}»")
        print(f"  Épocas máx. : {n_epochs}   Early stopping: {self.patience} sin mejora")
        print(f"  Modelo dir  : {self.model_dir}")
        print(f"{'═'*64}\n")

        epoch_times, t_start = [], time.time()
        for epoch in range(self.start_epoch, n_epochs):
            eta = (f"  ETA {_fmt_time(sum(epoch_times)/len(epoch_times) * (n_epochs - epoch))}"
                   if epoch_times else "")
            print(f"  Época {epoch+1:>4}/{n_epochs}  lr={self.optimizers[0].param_groups[0]['lr']:.2e}{eta}",
                  flush=True)
            t0 = time.time()
            tr = self._run_epoch(train_loader, True,  epoch, n_epochs)
            vl = self._run_epoch(val_loader,   False, epoch, n_epochs)
            for s in scheds:
                s.step()
            epoch_times.append(time.time() - t0)
            if len(epoch_times) > 5:
                epoch_times.pop(0)
            self.history['train'].append(tr)
            self.history['val'].append(vl)

            v = vl.get('loss', float('inf'))
            is_best = v < self.best_val
            if is_best:
                self.best_val, self.no_improve = v, 0
            else:
                self.no_improve += 1
            stop = self.patience > 0 and self.no_improve >= self.patience
            self.finished = stop or (epoch + 1 >= n_epochs)
            self.save(epoch, is_best)

            fmt = lambda d: '  '.join(f"{k}={x:.4f}" for k, x in d.items())
            print(f"         train: {fmt(tr)}")
            print(f"         val  : {fmt(vl)}  │ {_fmt_time(epoch_times[-1])}/época"
                  f"{' ◀ mejor' if is_best else ''}"
                  f"{f'  [sin mejora {self.no_improve}/{self.patience}]' if self.no_improve else ''}")
            if stop:
                print(f"\n  Early stopping tras {epoch+1} épocas.")
                break

        print(f"\n{'─'*64}")
        print(f"  Fase «{self.phase}» completada en {_fmt_time(time.time() - t_start)}.")
        print(f"  Mejor val: {self.best_val:.4f}   →   {self._p('best')}")
        print(f"{'─'*64}\n")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: train
# ══════════════════════════════════════════════════════════════════════════════

CONFIG_NAME = 'model_config.json'
PHASES      = ['tokenizer', 'masked', 'decision']


def _file_split(samples, frac=0.1, seed=1234):
    """
    Índices (train, val) separando por FICHERO: ninguna obra aporta ventanas a
    los dos lados. Determinista (misma partición en todas las fases y
    reanudaciones mientras no cambie el corpus). Los índices de val van
    barajados para que cada batch mezcle obras (hacen falta negativos).
    """
    import torch
    files = sorted({smp[0] for smp in samples}, key=lambda p: Path(p).name)
    if len(files) < 2:
        sys.exit("ERROR: hacen falta al menos 2 ficheros con ventanas para separar "
                 "validación por fichero.")
    g     = torch.Generator().manual_seed(seed)
    order = torch.randperm(len(files), generator=g).tolist()
    n_val = min(len(files) - 1, max(1, int(round(len(files) * frac))))
    val_files = {files[i] for i in order[:n_val]}
    tr = [i for i, smp in enumerate(samples) if smp[0] not in val_files]
    va = [i for i, smp in enumerate(samples) if smp[0] in val_files]
    va = [va[i] for i in torch.randperm(len(va), generator=g).tolist()]
    return tr, va


def _split_dataset(ds, frac=0.1):
    """Partición train/val por fichero (ver _file_split)."""
    from torch.utils.data import Subset
    tr, va = _file_split(ds.samples, frac)
    n_f, n_fv = (len({ds.samples[i][0] for i in idx}) for idx in (tr, va))
    print(f"[train] Validación por fichero: {len(tr)} ventanas de {n_f} obras (train) / "
          f"{len(va)} de {n_fv} obras (val)")
    return Subset(ds, tr), Subset(ds, va)


def _load_part(model, model_dir: Path, phase: str, kind: str = 'best'):
    """Carga *_best.pt o *_last.pt de una fase en el modelo. Devuelve True si existía."""
    import torch
    path = model_dir / f'{phase}_{kind}.pt'
    if not path.exists():
        return False
    state = torch.load(str(path), map_location='cpu')
    for name, sd in state.items():
        getattr(model, name).load_state_dict(sd)
    return True


def _freeze(*mods):
    for m in mods:
        m.eval()
        for p in m.parameters():
            p.requires_grad_(False)


def _train_tokenizer(args, model, dataset, device, model_dir, cfg):
    import torch
    import torch.nn.functional as F
    from torch.utils.data import DataLoader

    train_ds, val_ds = _split_dataset(dataset)
    kw = dict(batch_size=args.batch_size, collate_fn=_collate_fn, num_workers=0)
    train_loader = DataLoader(train_ds, shuffle=True,  **kw)
    val_loader   = DataLoader(val_ds,   shuffle=False, **kw)

    opt = torch.optim.AdamW(model.tok.parameters(), lr=args.lr, weight_decay=1e-4)
    pw  = torch.tensor(float(args.pos_weight), device=device)

    def run_batch(batch, training, epoch):
        x   = batch['x'].to(device)
        ctx = batch['context'].to(device)                       # (B, R, C, H, P)
        B   = x.size(0)
        ci  = torch.randint(0, ctx.size(2), (B,), device=device)
        xb  = ctx[torch.arange(B, device=device), :, ci]        # un compás de contexto al azar
        bars = torch.cat([x, xb], 0)
        with _amp_context(device):
            logits, commit, ppl, _ = model.tok(bars)
        logits = logits.float()
        bce  = F.binary_cross_entropy_with_logits(logits, bars, pos_weight=pw)
        loss = bce + 0.25 * commit
        if training:
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.tok.parameters(), 1.0)
            opt.step()
        with torch.no_grad():
            pred = logits > 0
            tgt  = bars > 0.5
            tp   = (pred & tgt).sum().float()
            f1   = 2 * tp / (pred.sum() + tgt.sum()).clamp(min=1)
        return {'loss': float(loss.detach()), 'bce': float(bce.detach()), 'commit': float(commit.detach()),
                'ppl': float(ppl), 'f1': float(f1)}

    tr = PhaseTrainer('tokenizer', model_dir, {'tok': model.tok}, ['tok'],
                      [model.tok], [opt], run_batch,
                      patience=args.patience, resume=args.resume)
    tr.train(train_loader, val_loader, args.tokenizer_epochs)


def _prepare_codes(args, model, dataset, device, model_dir, fresh: bool):
    """Carga el tokenizador, lo congela y tokeniza el corpus."""
    if not _load_part(model, model_dir, 'tokenizer'):
        sys.exit(f"ERROR: falta {model_dir}/tokenizer_best.pt — "
                 f"ejecuta antes: train --phase tokenizer")
    _freeze(model.tok)
    model.set_codebook(init_heads=fresh)
    model.to(device)
    code_ds = CodeDataset(dataset, model, device)
    return code_ds


def _train_masked(args, model, dataset, device, model_dir, cfg):
    import torch
    from torch.utils.data import DataLoader

    fresh = not (args.resume and (model_dir / 'masked_checkpoint.pt').exists())
    code_ds = _prepare_codes(args, model, dataset, device, model_dir, fresh)
    train_ds, val_ds = _split_dataset(code_ds)
    # opciones del contraste: línea de órdenes > model_config.json > defecto
    pick = lambda k, d: getattr(args, k) if getattr(args, k) is not None else cfg.get(k, d)
    weight = pick('contrast_weight', CONTRAST_WEIGHT_DEFAULT)
    tau    = pick('contrast_temp', CONTRAST_TEMP_DEFAULT)
    gap    = pick('contrast_min_gap', cfg['window_bars'] - 1)
    if weight < 0 or tau <= 0:
        sys.exit("ERROR: --contrast-weight debe ser ≥ 0 y --contrast-temp > 0")
    cfg.update(contrast_weight=weight, contrast_temp=tau, contrast_min_gap=gap)
    with open(model_dir / CONFIG_NAME, 'w') as f:
        json.dump(cfg, f, indent=2)
    code_ds.min_gap     = gap
    code_ds.fixed_pairs = set(val_ds.indices)
    print(f"[train] masked: contraste de estilo λ={weight}  τ={tau}  "
          f"separación mínima={max(gap, cfg['window_bars'] - 1)} compases")
    if weight > 0 and args.batch_size < 32:
        print(f"[train] ⚠  --batch-size {args.batch_size}: pocos negativos para el "
              f"contraste (mejor 64 o más).")
    kw = dict(batch_size=args.batch_size, collate_fn=_collate_codes, num_workers=0)
    train_loader = DataLoader(train_ds, shuffle=True,  **kw)
    val_loader   = DataLoader(val_ds,   shuffle=False, **kw)

    _freeze(model.net)               # θ no se entrena todavía
    opt = torch.optim.AdamW(model.masked.parameters(), lr=args.lr, weight_decay=1e-2)

    def run_batch(batch, training, epoch):
        ctx, codes = batch['ctx'].to(device), batch['codes'].to(device)
        ten, rm    = batch['tension'].to(device), batch['role_mask'].to(device)
        with _amp_context(device):
            ce, acc = model.loss_masked(ctx, ten, rm, codes, ctx_drop=args.context_dropout)
        total, con, pair_acc = ce, 0.0, 0.0
        pair = batch['has_pair']
        if bool(pair.any()):
            za = model.masked.style_from_codes(ctx[pair.to(device)])
            zb = model.masked.style_from_codes(batch['ctx2'][pair].to(device))
            c_loss, pair_acc, n = _contrastive_loss(
                za, zb, batch['file_id'][pair].to(device), tau)
            if n:
                total, con = ce + weight * c_loss, float(c_loss.detach())
        if training:
            opt.zero_grad()
            total.backward()
            torch.nn.utils.clip_grad_norm_(model.masked.parameters(), 1.0)
            opt.step()
        # 'loss' sigue siendo la CE: decide el mejor modelo y el early stopping
        return {'loss': float(ce.detach()), 'acc': float(acc),
                'con': con, 'pair_acc': pair_acc}

    tr = PhaseTrainer('masked', model_dir, {'masked': model.masked}, ['masked'],
                      [model.masked], [opt], run_batch,
                      patience=args.patience, resume=args.resume)
    tr.train(train_loader, val_loader, args.epochs)


def _train_decision(args, model, dataset, device, model_dir, cfg):
    import copy
    import torch
    from torch.utils.data import DataLoader

    fresh = not (args.resume and (model_dir / 'decision_checkpoint.pt').exists())
    code_ds = _prepare_codes(args, model, dataset, device, model_dir, fresh)
    if not _load_part(model, model_dir, 'masked'):
        sys.exit(f"ERROR: falta {model_dir}/masked_best.pt — "
                 f"ejecuta antes: train --phase masked")
    if fresh:
        model.net.load_state_dict(model.masked.state_dict())     # θ arranca desde φ
    model.aux = copy.deepcopy(model.masked).to(device)           # ψ arranca desde φ
    model.set_codebook(init_heads=False)
    model.to(device)

    model.net.requires_grad_(True)               # θ se había congelado durante la fase «masked»
    model.aux.requires_grad_(True)
    model.net.train()
    _freeze(model.tok, model.masked)
    for n in (model.net, model.aux):
        for p in n.style_enc.parameters():       # el espacio de estilo queda fijo (φ = θ = ψ)
            p.requires_grad_(False)
    if getattr(args, 'theta_train', 'full') == 'adapter':
        # tronco congelado como prior (= φ); solo se adapta la entrada ξ y las cabezas
        model.net.requires_grad_(False)
        for mod in (model.net.z_in, model.net.t_mlp, model.net.norm, model.net.out,
                    model.net.code_head, model.net.code_wide):
            mod.requires_grad_(True)
        model.net.pos_dec.requires_grad_(True)
        n_tr = sum(p.numel() for p in model.net.parameters() if p.requires_grad)
        n_all = sum(p.numel() for p in model.net.parameters())
        print(f"[train] θ en modo adapter: {n_tr/1e6:.2f}M de {n_all/1e6:.2f}M parámetros entrenables")

    train_ds, val_ds = _split_dataset(code_ds)
    kw = dict(batch_size=args.batch_size, collate_fn=_collate_codes, num_workers=0)
    train_loader = DataLoader(train_ds, shuffle=True,  **kw)
    val_loader   = DataLoader(val_ds,   shuffle=False, **kw)

    lr    = args.decision_lr
    opt_t = torch.optim.AdamW([p for p in model.net.parameters() if p.requires_grad],
                              lr=lr, weight_decay=0.0)
    opt_a = torch.optim.AdamW([p for p in model.aux.parameters() if p.requires_grad],
                              lr=lr, weight_decay=0.0)
    n_ep       = args.decision_epochs
    corr_start = int(round(n_ep * (1.0 - args.correction_frac)))
    print(f"[train] decision: DM en épocas 1–{corr_start}; "
          f"DM + corrección en {corr_start + 1}–{n_ep}")

    def run_batch(batch, training, epoch):
        ctx, codes = batch['ctx'].to(device), batch['codes'].to(device)
        ten, rm    = batch['tension'].to(device), batch['role_mask'].to(device)
        if not training:
            with _amp_context(device):
                ce_s, ce_r, ent = model.decision_eval(ctx, ten, rm, codes)
            return {'loss': abs(ce_s - ce_r), 'judge': ce_s, 'real': ce_r, 'ent': ent}
        use_corr = epoch >= corr_start
        with _amp_context(device):
            loss, chat, met = model.decision_losses(
                ctx, ten, rm, use_corr=use_corr, lam=args.correction_weight,
                corr_frac=args.correction_samples, corr_rounds=args.correction_rounds,
                cfg=args.cfg_scale)
        opt_t.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.net.parameters(), 1.0)
        opt_t.step()
        with _amp_context(device):
            a_loss, _ = model.aux_loss(ctx, ten, rm, chat)
        opt_a.zero_grad()
        a_loss.backward()
        torch.nn.utils.clip_grad_norm_(model.aux.parameters(), 1.0)
        opt_a.step()
        return {'loss': float(loss.detach()), 'dm': met['dm'], 'corr': met['corr'],
                'ent': met['ent'], 'aux': float(a_loss.detach())}

    tr = PhaseTrainer('decision', model_dir, {'net': model.net, 'aux': model.aux},
                      ['net'], [model.net, model.aux], [opt_t, opt_a], run_batch,
                      patience=args.patience, resume=args.resume)
    tr.train(train_loader, val_loader, n_ep)


def cmd_train(args):
    import numpy as np
    import torch

    if args.seed is not None:
        torch.manual_seed(args.seed)
        np.random.seed(args.seed)

    data_dir  = Path(args.data_dir)
    model_dir = Path(args.model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    device = 'cuda' if torch.cuda.is_available() else 'cpu'

    for legacy in ('latent_dim', 'diffusion_steps'):
        if getattr(args, legacy, None) is not None:
            print(f"[train] ⚠  --{legacy.replace('_', '-')} se acepta por compatibilidad "
                  f"con diffusion_composer y se ignora.")

    cfg_path = model_dir / CONFIG_NAME
    keep_cfg = cfg_path.exists() and (args.resume or args.phase in ('masked', 'decision'))
    disabled     = set(getattr(args, 'disable_roles', None) or [])
    active_roles = [r for r in ROLES if r not in disabled]
    if keep_cfg:
        with open(cfg_path) as f:
            cfg = json.load(f)
        active_roles = list(cfg['roles'])        # los roles los fija la arquitectura guardada
        disabled = set(ROLES) - set(active_roles)
    if disabled:
        print(f"[train] Roles deshabilitados : {', '.join(sorted(disabled))}")
        print(f"[train] Roles activos        : {', '.join(active_roles)}")

    print("[train] Cargando dataset ...")
    dataset = MidiRollDataset(str(data_dir), roles=active_roles)
    sample      = dataset[0]
    n_roles     = sample['x'].shape[0]
    resolution  = sample['x'].shape[1]
    n_pitch     = dataset.n_pitch
    ctx_bars    = sample['context'].shape[1]
    window_bars = ctx_bars + 1
    tension_dim = sample['tension'].shape[0]

    _first_npz = sorted(Path(data_dir).glob('*.npz'))[0]
    _meta      = json.loads(str(np.load(str(_first_npz), allow_pickle=True)['meta_json'][0]))
    pitch_lo, pitch_hi = _meta.get('pitch_lo', 0), _meta.get('pitch_hi', 127)

    if keep_cfg:
        print(f"[train] Arquitectura leída de {cfg_path} (se ignoran los flags de arquitectura)")
    else:
        if args.base_channels % 8 != 0:
            sys.exit("ERROR: --base-channels debe ser múltiplo de 8")
        if args.d_model % args.heads != 0:
            sys.exit("ERROR: --d-model debe ser múltiplo de --heads")
        gt, gp, n_codes = _code_grid(resolution, n_pitch, args.time_stride, args.pitch_stride)
        cfg = {
            'model_version':   MODEL_VERSION,
            'style_dim':       args.style_dim,
            'tension_dim':     tension_dim,
            'n_roles':         n_roles,
            'roles':           dataset.roles,
            'window_bars':     window_bars,
            'resolution':      resolution,
            'n_pitch':         n_pitch,
            'pitch_lo':        pitch_lo,
            'pitch_hi':        pitch_hi,
            'codebook_size':   args.codebook_size,
            'code_dim':        args.code_dim,
            'latent_dim':      args.code_dim,      # informativo (compat. con diffusion_composer)
            'time_stride':     args.time_stride,
            'pitch_stride':    args.pitch_stride,
            'n_codes':         n_codes,
            'code_grid':       [gt, gp],
            'base_channels':   args.base_channels,
            'd_model':         args.d_model,
            'layers':          args.layers,
            'heads':           args.heads,
            'rho':             args.rho,
            'sigma':           args.sigma,
            'decoder_dropout': args.decoder_dropout,
            'pos_weight':      args.pos_weight,
        }
        with open(cfg_path, 'w') as f:
            json.dump(cfg, f, indent=2)

    print(f"[train] n_roles={n_roles}  resolution={resolution}  n_pitch={n_pitch}  "
          f"window_bars={window_bars}  tension_dim={tension_dim}")
    print(f"[train] códigos por compás N={cfg['n_codes']} (rejilla {cfg['code_grid'][0]}×{cfg['code_grid'][1]})  "
          f"codebook={cfg['codebook_size']}×{cfg['code_dim']}  dispositivo={device}")

    model = _build_from_cfg(cfg).to(device)
    n_par = lambda m: sum(p.numel() for p in m.parameters()) / 1e6
    print(f"[train] parámetros: tokenizador {n_par(model.tok):.1f}M  "
          f"θ/φ/ψ {n_par(model.net):.1f}M cada uno")

    phases = PHASES if args.phase == 'all' else [args.phase]
    runners = {'tokenizer': _train_tokenizer, 'masked': _train_masked,
               'decision': _train_decision}
    for ph in phases:
        runners[ph](args, model, dataset, device, model_dir, cfg)


# ══════════════════════════════════════════════════════════════════════════════
#  UTILIDADES DE CARGA
# ══════════════════════════════════════════════════════════════════════════════

def _device():
    import torch
    return 'cuda' if torch.cuda.is_available() else 'cpu'


def _load_model_and_config(model_dir: Path, need=('tokenizer',),
                           any_of=('decision', 'masked'), checkpoint='best'):
    """
    Carga model_config.json y los pesos de las fases indicadas.
      need     fases imprescindibles (tokenizer, masked, decision)
      any_of   al menos una de estas fases debe existir (estilo/contexto)
      checkpoint  'best' o 'last' (solo afecta a la fase decision)
    """
    cfg_path = model_dir / CONFIG_NAME
    if not cfg_path.exists():
        raise FileNotFoundError(f"No se encontró {cfg_path}. ¿Has ejecutado train?")
    with open(cfg_path) as f:
        cfg = json.load(f)
    if cfg.get('model_version') != MODEL_VERSION:
        raise ValueError(f"{cfg_path} es de otra versión "
                         f"({cfg.get('model_version')!r}); este script usa {MODEL_VERSION!r}.")
    model = _build_from_cfg(cfg)
    have = {}
    for ph in PHASES:
        have[ph] = _load_part(model, model_dir, ph, checkpoint if ph == 'decision' else 'best')
    for ph in need:
        if not have[ph]:
            raise FileNotFoundError(f"Falta {model_dir}/{ph}_best.pt — "
                                    f"ejecuta: train --phase {ph}")
    if any_of and not any(have[p] for p in any_of):
        raise FileNotFoundError(f"Falta al menos una de {list(any_of)} en {model_dir} — "
                                f"ejecuta train --phase masked (y decision)")
    model.have = have
    model.set_codebook()
    model.eval()
    return model, cfg


def _style_net(model):
    """La red cuyo codificador de estilo está entrenado (θ si existe, si no φ)."""
    return model.net if model.have['decision'] else model.masked


def _fit_tension(mat, tension_dim: int):
    """Ajusta una matriz de tensión (n, d) a la dimensión del modelo (relleno/recorte)."""
    import numpy as np
    n, d = mat.shape
    if d == tension_dim:
        return mat
    out = np.zeros((n, tension_dim), dtype=np.float32)
    k = min(d, tension_dim)
    out[:, :k] = mat[:, :k]
    return out


def _rolls_to_bars(rolls: dict, cfg: dict):
    """rolls por rol → array (n_bars, N_ROLES, res, n_pitch) (roles ausentes = silencio)."""
    import numpy as np
    n_bars = min(r.shape[0] for r in rolls.values())
    out = np.zeros((n_bars, cfg['n_roles'], cfg['resolution'], cfg.get('n_pitch', 128)),
                   dtype=np.float32)
    for ri, role in enumerate(cfg['roles']):
        if role in rolls:
            out[:, ri] = rolls[role][:n_bars]
    return out


def _encode_midi(model, midi_path: str, cfg: dict, device):
    """MIDI → (rolls, bars np (nb,R,H,P), codes tensor (nb,N))."""
    import torch
    rolls = _midi_to_rolls(midi_path, cfg)
    if not rolls:
        raise ValueError(f"No se pudieron extraer rolls de {midi_path}")
    bars  = _rolls_to_bars(rolls, cfg)
    codes = model.encode_bars(torch.from_numpy(bars).to(device))
    return rolls, bars, codes


def _silence_codes(model, cfg, device):
    """Códigos de un compás vacío (relleno de contexto al inicio de la obra)."""
    import torch
    z = torch.zeros(1, cfg['n_roles'], cfg['resolution'], cfg.get('n_pitch', 128), device=device)
    return model.encode_bars(z)            # (1, N)


def _ctx_window(codes, end: int, ctx_bars: int, silence):
    """Códigos de los compases [end-ctx_bars, end) → (1, ctx_bars, N); relleno con silencio."""
    import torch
    lo   = end - ctx_bars
    rows = []
    for b in range(lo, end):
        rows.append(codes[b:b + 1] if 0 <= b < codes.size(0) else silence)
    return torch.cat(rows, 0).unsqueeze(0)


def _style_of_codes(model, codes, cfg, silence, max_windows: int = 64):
    """
    z_style de una obra: media del codificador de estilo sobre todas las
    ventanas de contexto (hasta max_windows), no solo la primera.  → (style_dim,) np
    """
    import torch
    C   = cfg['window_bars'] - 1
    nb  = codes.size(0)
    ends = list(range(C, nb + 1)) or [nb]
    if len(ends) > max_windows:
        step = len(ends) / max_windows
        ends = [ends[int(i * step)] for i in range(max_windows)]
    ctx = torch.cat([_ctx_window(codes, e, C, silence) for e in ends], 0)
    with torch.no_grad():
        z = _style_net(model).style_from_codes(ctx)
    return z.mean(0).float().cpu().numpy()


def _gen_codes(model, ctx, ten, rm, style, sampler='jeveration', temperature=1.0,
               steps=8, cfg_scale=3.0, candidates=1, generator=None):
    """
    Un compás nuevo → códigos (1, N).
      jeveration : UNA decisión conjunta (ξ → un forward → N códigos)
      maskgit    : línea base multi-paso con el modelo enmascarado φ
    Con candidates > 1 se generan varios y gana el que mejor puntúa el juez φ.
    """
    import torch
    B = max(int(candidates), 1)
    rep = lambda t: None if t is None else t.expand(B, *t.shape[1:]).contiguous()
    ctx_b, ten_b, rm_b, sty_b = rep(ctx), rep(ten), rep(rm), rep(style)
    if sampler == 'maskgit':
        zeros = torch.zeros(B, model.n_codes, dtype=torch.long, device=ctx.device)
        allm  = torch.ones(B, model.n_codes, dtype=torch.bool, device=ctx.device)
        codes = model.maskgit_complete(ctx_b, ten_b, rm_b, zeros, allm, steps=steps,
                                       cfg=cfg_scale, temperature=temperature,
                                       style=sty_b, generator=generator)
    else:
        codes, _ = model.sample_codes(ctx_b, ten_b, rm_b, sty_b, temperature, generator)
    if B > 1 and model.have['masked']:
        sc   = model.score_codes(ctx_b, ten_b, rm_b, codes, sty_b, generator=generator)
        best = int(sc.argmax())
        return codes[best:best + 1]
    return codes[:1]


def _edit_codes(model, ctx, ten, rm, style, ref_codes, strength, steps=8,
                cfg_scale=3.0, temperature=1.0, generator=None):
    """
    Variación de un compás de referencia: se re-enmascara una fracción
    `strength` de sus códigos y φ los completa (0 = copia, 1 = libre).
    """
    import torch
    if strength <= 0:
        return ref_codes
    B    = ref_codes.size(0)
    mask = model._rand_mask(B, torch.full((B,), min(strength, 1.0), device=ref_codes.device),
                            generator)
    return model.maskgit_complete(ctx, ten, rm, ref_codes, mask, steps=steps, cfg=cfg_scale,
                                  temperature=temperature, style=style, generator=generator)


def _make_generator(device, seed):
    import torch
    if seed is None:
        return None
    return torch.Generator(device=device).manual_seed(int(seed))


def _resolve_threshold(args, bar_np):
    """--threshold (fijo) > --threshold-pct (adaptativo) > 0.5 (decoder VQ con BCE)."""
    thr = getattr(args, 'threshold', None)
    if thr is not None:
        return float(thr), f'fijo ({thr})'
    pct = getattr(args, 'threshold_pct', None)
    if pct is not None:
        return _adaptive_threshold(bar_np, percentile=pct), f'p{pct}'
    return 0.5, 'por defecto (0.5)'


def _diag_first_bar(bar_np, thr, thr_method, quiet=False):
    import numpy as np
    vmin, vmax, vmean = float(bar_np.min()), float(bar_np.max()), float(bar_np.mean())
    p50, p90, p99 = (float(np.percentile(bar_np, q)) for q in (50, 90, 99))
    n_active = int((bar_np > thr).sum())
    density  = 100 * n_active / bar_np.size
    print(f"\n  [diag] Compás 0 — salida del decoder:")
    print(f"         min={vmin:.4f}  mean={vmean:.4f}  p50={p50:.4f}  "
          f"p90={p90:.4f}  p99={p99:.4f}  max={vmax:.4f}")
    print(f"         Umbral {thr_method}: {thr:.4f}  →  {n_active} píxeles activos ({density:.2f}%)")
    if quiet:
        return
    if density < 0.2:
        print(f"  [diag] ⚠  Densidad baja ({density:.2f}%) — prueba --threshold 0.3")
    elif density > 8.0:
        print(f"  [diag] ⚠  Densidad alta ({density:.2f}%) — prueba --threshold 0.7")
    elif vmax < 0.05:
        print(f"  [diag] ⚠  Activaciones muy bajas (max={vmax:.4f}): "
              f"el tokenizador o el generador necesitan más entrenamiento.")


# ══════════════════════════════════════════════════════════════════════════════
#  PERFILES DE TENSIÓN, MIDI ↔ ROLLS Y RENDERER  (idénticos a diffusion_composer.py)
# ══════════════════════════════════════════════════════════════════════════════

def _midi_to_rolls(midi_path: str, cfg: dict) -> dict:
    import mido, numpy as np

    mid         = mido.MidiFile(midi_path)
    resolution  = cfg['resolution']
    window_bars = cfg['window_bars']

    note_lists = _extract_note_lists(mid)
    if not note_lists:
        raise ValueError(f"No se encontraron notas en {midi_path}")

    tpb       = mid.ticks_per_beat
    tpbar     = tpb * 4
    max_tick  = max((e for nl in note_lists.values() for e in [n[1] for n in nl]), default=0)
    total_bars = max(1, int(max_tick / tpbar) + 1)

    # Roles activos y rango de pitch según la config del modelo entrenado
    active_roles = cfg.get('roles', ROLES)
    pitch_lo     = cfg.get('pitch_lo', 0)
    pitch_hi     = cfg.get('pitch_hi', 127)
    do_crop      = (pitch_lo, pitch_hi) != (0, 127)

    role_map = RoleAssigner().assign(mid)
    conv     = PianoRollConverter(resolution=resolution, window_bars=window_bars)
    rolls    = {}
    for role, stream_key in role_map.items():
        if role not in active_roles:
            continue
        notes = note_lists[stream_key]
        roll  = conv.notes_to_roll(notes, tpb * 4, total_bars)
        if do_crop:
            roll = _crop_pitch(roll, pitch_lo, pitch_hi)
        rolls[role] = roll

    return rolls


def _tension_profile(profile: str, n_bars: int, tension_dim: int) -> 'np.ndarray':
    import numpy as np

    t = np.linspace(0, 1, n_bars)
    if profile == 'flat':
        curve = np.full(n_bars, 0.5)
    elif profile == 'arch':
        curve = np.sin(t * np.pi)
    elif profile == 'rise':
        curve = t
    elif profile == 'fall':
        curve = 1.0 - t
    elif Path(profile).exists():
        with open(profile) as f:
            raw   = json.load(f)
        raw_t = np.interp(t, np.linspace(0, 1, len(raw)), raw)
        curve = raw_t
    else:
        print(f"[compose] Perfil '{profile}' desconocido — usando arch")
        curve = np.sin(t * np.pi)

    # Expandir curva escalar → vector de tensión completo
    out = np.zeros((n_bars, tension_dim), dtype=np.float32)
    out[:, 0] = curve          # tension_lerdahl
    out[:, 1] = curve * 0.7   # density
    out[:, 7] = curve          # arousal
    return out


def _adaptive_threshold(roll: 'np.ndarray', percentile: float = 85.0) -> float:
    """
    Calcula un umbral adaptativo para binarizar el piano roll del decoder.

    Para distribuciones bimodales (v3: casi todo cero, picos en 1.0):
        Usa el percentil sobre TODOS los valores, no solo los >0.001.
        Con percentile=99 y distribución 99% ceros → umbral ~0.0, deja pasar las notas.
        Con percentile=99.9 → umbral más alto → menos notas.

    Para distribuciones continuas (v1/v2: valores dispersos entre 0 y 1):
        Usa el percentil sobre valores >0.001 como antes.

    El rango útil:
        Distribución bimodal (v3): percentile=99.0–99.9
        Distribución continua (v1/v2): percentile=85–97
    """
    import numpy as np
    flat = roll.flatten()

    # Detectar si la distribución es bimodal:
    # si más del 90% de valores son < 0.01, es bimodal
    frac_near_zero = float((flat < 0.01).mean())
    if frac_near_zero > 0.90:
        # Bimodal: usar percentil sobre todos los valores
        thr = float(np.percentile(flat, percentile))
        return max(thr, 1e-4)   # nunca cero
    else:
        # Continua: usar percentil sobre valores activos
        nonzero = flat[flat > 0.001]
        if len(nonzero) == 0:
            return 0.5
        return float(np.percentile(nonzero, percentile))


def _rolls_to_midi(bars_per_role: dict, cfg: dict, palette: dict,
                   output_path: str, bpm: float = 120.0,
                   threshold: float = None,
                   adaptive_per_bar: bool = False):
    """
    Convierte rolls continuos [0,1] → MIDI.

    threshold: umbral de binarización global. Si None, se calcula adaptativamente.
    adaptive_per_bar: si True, los compases cuyo máximo sea menor que el umbral
                      global usan un umbral local (max * 0.5) para no quedar vacíos.
    """
    import mido, numpy as np

    resolution  = cfg['resolution']
    tpb         = 480
    ticks_bar   = tpb * 4
    ticks_tick  = ticks_bar / resolution

    mid        = mido.MidiFile(ticks_per_beat=tpb)
    tempo_val  = int(60_000_000 / bpm)
    t0 = mido.MidiTrack()
    t0.append(mido.MetaMessage('set_tempo', tempo=tempo_val, time=0))
    mid.tracks.append(t0)

    n_notes_total = 0

    # Rango de pitch del modelo entrenado (puede ser un subconjunto de 0–127)
    pitch_lo = cfg.get('pitch_lo', 0)
    pitch_hi = cfg.get('pitch_hi', 127)
    do_expand = (pitch_lo, pitch_hi) != (0, 127)

    for role in cfg['roles']:
        if role not in bars_per_role:
            continue
        roll = bars_per_role[role]   # (n_bars, res, n_pitch)

        # Reexpandir al espacio MIDI completo si el roll fue recortado
        if do_expand:
            roll = _pad_pitch(roll, pitch_lo, n_full=128)
        # A partir de aquí roll tiene siempre shape (n_bars, res, 128)

        # Umbral adaptativo por rol
        thr = threshold if threshold is not None else _adaptive_threshold(roll)

        pal  = palette.get(role, {})
        prog = int(pal.get('program', 0))
        ch   = int(pal.get('channel', 0))
        vel  = int(pal.get('velocity', 80))

        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message('program_change', program=prog, channel=ch, time=0))

        # Binarizar con umbral — por compás si adaptive_per_bar está activo
        if adaptive_per_bar:
            binary = np.zeros_like(roll)
            for b in range(roll.shape[0]):
                bar_max = roll[b].max()
                if bar_max >= thr:
                    # Compás normal: usar umbral global
                    bar_thr = thr
                elif bar_max >= 0.1:
                    # Compás débil pero con señal real: umbral local
                    bar_thr = bar_max * 0.5
                else:
                    # Compás sin señal real (solo ruido): dejar vacío
                    bar_thr = 1.1   # umbral imposible → compás vacío
                binary[b] = (roll[b] > bar_thr).astype(np.float32)
        else:
            binary = (roll > thr).astype(np.float32)

        # Suavizado temporal mínimo: eliminar notas aisladas de 1 tick
        for b in range(binary.shape[0]):
            for p in range(128):
                col = binary[b, :, p]
                for t in range(1, len(col) - 1):
                    if col[t] == 1 and col[t-1] == 0 and col[t+1] == 0:
                        binary[b, t, p] = 0

        events = []
        n_bars_r, res_r, _ = binary.shape
        for bar in range(n_bars_r):
            for tick in range(res_r):
                abs_tick = int((bar * res_r + tick) * ticks_tick)
                for pitch in range(128):
                    cur  = binary[bar, tick, pitch] > 0
                    prev = binary[bar, tick - 1, pitch] > 0 if tick > 0 \
                           else (binary[bar - 1, -1, pitch] > 0 if bar > 0 else False)
                    if cur and not prev:
                        events.append((abs_tick, 'on',  pitch))
                    elif not cur and prev:
                        events.append((abs_tick, 'off', pitch))

        last_tick = int(n_bars_r * res_r * ticks_tick)
        for pitch in range(128):
            if binary[-1, -1, pitch] > 0:
                events.append((last_tick, 'off', pitch))

        n_notes_total += sum(1 for e in events if e[1] == 'on')

        events.sort(key=lambda e: (e[0], 0 if e[1] == 'off' else 1))
        prev_tick = 0
        for abs_tick, etype, pitch in events:
            delta = abs_tick - prev_tick
            if etype == 'on':
                track.append(mido.Message('note_on',  channel=ch, note=pitch, velocity=vel, time=delta))
            else:
                track.append(mido.Message('note_off', channel=ch, note=pitch, velocity=0,   time=delta))
            prev_tick = abs_tick

        # Garantizar duración completa aunque los últimos compases estén vacíos
        remaining = last_tick - prev_tick
        if remaining > 0:
            track.append(mido.MetaMessage('end_of_track', time=remaining))

    mid.save(_ensure_parent(output_path))
    return n_notes_total


def _load_palette(palette_path: str, cfg: dict) -> dict:
    DEFAULT_PALETTE = {
        'melody':        {'program': 73, 'channel': 0, 'velocity': 90},
        'counterpoint':  {'program': 68, 'channel': 1, 'velocity': 80},
        'accompaniment': {'program': 48, 'channel': 2, 'velocity': 70},
        'bass':          {'program': 43, 'channel': 3, 'velocity': 85},
        'percussion':    {'program':  0, 'channel': 9, 'velocity': 90},
    }
    with open(palette_path) as f:
        user = json.load(f)
    palette = {**DEFAULT_PALETTE}
    bad = [k for k, v in user.items() if not isinstance(v, dict)]
    if bad:
        sys.exit(
            f"ERROR: '{palette_path}' no es una paleta de roles "
            f"({{rol: {{program, channel, velocity}}}}); la clave '{bad[0]}' "
            f"no es un objeto. Si es la salida de 'style-corpus' o 'encode' "
            f"(centroide de estilo), úsala con 'transfer --style-from/--style-to', "
            f"no con --palette.")
    for role, params in user.items():
        palette[role] = {**DEFAULT_PALETTE.get(role, {}), **params}
    return palette


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: encode
# ══════════════════════════════════════════════════════════════════════════════

def _encode_style(model, midi_path, cfg, device):
    """→ (z_context (code_dim,), z_style (style_dim,), rolls, tension_mean)."""
    import numpy as np
    rolls, bars, codes = _encode_midi(model, midi_path, cfg, device)
    silence = _silence_codes(model, cfg, device)
    z_style = _style_of_codes(model, codes, cfg, silence)
    z_ctx   = _style_net(model).cb[codes].mean((0, 1)).float().cpu().numpy()
    tension = TensionExtractor().extract_bar_vectors(rolls, bars.shape[0]).mean(axis=0)
    return z_ctx, z_style, rolls, tension


def cmd_encode(args):
    model_dir = Path(args.model_dir)
    device = _device()
    print(f"[encode] Cargando modelo desde {model_dir} ...")
    model, cfg = _load_model_and_config(model_dir)
    model.to(device)

    print(f"[encode] Procesando {args.input} ...")
    z_ctx, z_style, rolls, tension_mean = _encode_style(model, args.input, cfg, device)

    out_path = args.output or (Path(args.input).stem + '.style.json')
    payload  = {
        'source':       args.input,
        'model_dir':    str(model_dir),
        'style_dim':    cfg['style_dim'],
        'z_context':    z_ctx.tolist(),
        'z_style':      z_style.tolist(),
        'tension_mean': tension_mean.tolist(),
        'roles_found':  list(rolls.keys()),
    }
    with open(_ensure_parent(out_path), 'w') as f:
        json.dump(payload, f, indent=2)
    print(f"[encode] Guardado en {out_path}")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: style-corpus
# ══════════════════════════════════════════════════════════════════════════════

def cmd_style_corpus(args):
    """Centroide de z_style de una carpeta de MIDIs (.json compatible con encode)."""
    import numpy as np

    model_dir = Path(args.model_dir)
    input_dir = Path(args.input_dir)
    device = _device()
    print(f"[style-corpus] Cargando modelo desde {model_dir} ...")
    model, cfg = _load_model_and_config(model_dir)
    model.to(device)

    midi_files = sorted(list(input_dir.glob('*.mid')) + list(input_dir.glob('*.midi')))
    if not midi_files:
        print(f"[style-corpus] No se encontraron archivos MIDI en {input_dir}")
        sys.exit(1)
    print(f"[style-corpus] {len(midi_files)} archivos MIDI encontrados\n")

    z_styles, z_contexts, tensions, skipped = [], [], [], 0
    for midi_path in midi_files:
        try:
            zc, zs, _, tm = _encode_style(model, str(midi_path), cfg, device)
            z_styles.append(zs); z_contexts.append(zc); tensions.append(tm)
            print(f"  [OK] {midi_path.stem}")
        except Exception as e:
            print(f"  [SKIP] {midi_path.stem} — {e}")
            skipped += 1
    if not z_styles:
        print("[style-corpus] No se pudo encodear ningún MIDI.")
        sys.exit(1)

    z_style_std = float(np.std(z_styles))
    out_path = args.output or f"z_corpus_{input_dir.stem}.json"
    payload = {
        'source':       str(input_dir),
        'model_dir':    str(model_dir),
        'n_files':      len(z_styles),
        'n_skipped':    skipped,
        'latent_dim':   cfg['code_dim'],
        'style_dim':    cfg['style_dim'],
        'z_context':    np.mean(z_contexts, axis=0).tolist(),
        'z_style':      np.mean(z_styles, axis=0).tolist(),
        'z_style_std':  z_style_std,
        'tension_mean': np.mean(tensions, axis=0).tolist(),
        'roles_found':  cfg['roles'],
    }
    with open(_ensure_parent(out_path), 'w') as f:
        json.dump(payload, f, indent=2)
    print(f"\n[style-corpus] Archivos procesados : {len(z_styles)}")
    print(f"[style-corpus] Archivos omitidos   : {skipped}")
    print(f"[style-corpus] Cohesión del corpus (std z_style): {z_style_std:.4f}")
    if z_style_std > 1.0:
        print("[style-corpus] ⚠  std alto — el corpus puede ser heterogéneo. "
              "Considera usar subcarpetas más homogéneas.")
    print(f"[style-corpus] Centroide guardado en {out_path}")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: transfer
# ══════════════════════════════════════════════════════════════════════════════

def cmd_transfer(args):
    """
    Transfiere el estilo de un corpus A → B a una canción:
        z_nuevo = z_canción + strength · (z_B − z_A)   (--progressive: 0 → strength)
    Cada compás se obtiene re-enmascarando una fracción --denoise-strength de
    los códigos del original y completándolos con φ condicionado en z_nuevo.
    """
    import torch, numpy as np

    model_dir = Path(args.model_dir)
    device = _device()
    print(f"[transfer] Cargando modelo desde {model_dir} ...")
    model, cfg = _load_model_and_config(model_dir, need=('tokenizer', 'masked'),
                                        checkpoint=args.checkpoint)
    model.to(device)
    palette = _load_palette(args.palette, cfg)

    with open(args.style_from) as f:
        data_A = json.load(f)
    with open(args.style_to) as f:
        data_B = json.load(f)
    z_A = np.array(data_A['z_style'], dtype=np.float32)
    z_B = np.array(data_B['z_style'], dtype=np.float32)
    delta_z = z_B - z_A
    print(f"[transfer] Estilo origen : {args.style_from}  (n={data_A.get('n_files', '?')} MIDIs)")
    print(f"[transfer] Estilo destino: {args.style_to}  (n={data_B.get('n_files', '?')} MIDIs)")
    print(f"[transfer] |Δz| = {float(np.linalg.norm(delta_z)):.4f}  "
          f"strength={args.strength}  progressive={args.progressive}")

    print(f"[transfer] Procesando input: {args.input} ...")
    rolls_ref, bars, codes = _encode_midi(model, args.input, cfg, device)
    silence = _silence_codes(model, cfg, device)
    z_in    = _style_of_codes(model, codes, cfg, silence)
    n_bars  = bars.shape[0]
    C       = cfg['window_bars'] - 1
    role_list = cfg['roles']

    tension_matrix = _fit_tension(
        TensionExtractor().extract_bar_vectors(rolls_ref, n_bars), cfg['tension_dim'])
    rm  = torch.ones(1, cfg['n_roles'], dtype=torch.bool, device=device)
    gen = _make_generator(device, args.seed)

    ctx = _ctx_window(codes, C, C, silence)            # primeros C compases del input
    bars_per_role = {role: [] for role in role_list}
    thr, thr_method = None, ''
    print(f"[transfer] Generando {n_bars} compases ...")
    for bar_idx in range(n_bars):
        bar_strength = (args.strength * (bar_idx / max(n_bars - 1, 1))
                        if args.progressive else args.strength)
        sty = torch.tensor(z_in + bar_strength * delta_z, device=device).unsqueeze(0)
        ten = torch.tensor(tension_matrix[bar_idx], device=device).unsqueeze(0)
        with torch.no_grad():
            new = _edit_codes(model, ctx, ten, rm, sty, codes[bar_idx:bar_idx + 1],
                              args.denoise_strength, steps=args.steps,
                              cfg_scale=args.cfg_scale, temperature=args.temperature,
                              generator=gen)
            bar_np = model.decode(new)[0].cpu().numpy()
        if bar_idx == 0:
            thr, thr_method = _resolve_threshold(args, bar_np)
            _diag_first_bar(bar_np, thr, thr_method, quiet=True)
        for ridx, role in enumerate(role_list):
            bars_per_role[role].append(bar_np[ridx])
        ctx = torch.cat([ctx[:, 1:], new.unsqueeze(1)], 1)
        print(f"\r  Compás {bar_idx + 1}/{n_bars}", end='', flush=True)
    print()

    final_rolls = {r: np.stack(b, axis=0) for r, b in bars_per_role.items() if b}
    n_notes = _rolls_to_midi(final_rolls, cfg, palette, args.output, bpm=args.bpm, threshold=thr)
    print(f"[transfer] MIDI guardado en {args.output}  ({n_notes} notas, umbral={thr:.3f})")
    if n_notes == 0:
        print("[transfer] ⚠  MIDI vacío. Prueba con --threshold 0.3 "
              "o aumenta --denoise-strength.")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: compose
# ══════════════════════════════════════════════════════════════════════════════

def cmd_compose(args):
    import torch, numpy as np

    model_dir = Path(args.model_dir)
    device = _device()
    mode = args.mode
    one_step = (args.sampler == 'jeveration') and mode != 'denoise'
    need = ['tokenizer', 'decision' if one_step else 'masked']
    if args.candidates > 1 and 'masked' not in need:
        need.append('masked')
    print(f"[compose] Cargando modelo desde {model_dir} ...")
    model, cfg = _load_model_and_config(model_dir, need=tuple(need), checkpoint=args.checkpoint)
    model.to(device)
    palette = _load_palette(args.palette, cfg)

    n_bars, tension_dim = args.bars, cfg['tension_dim']
    C = cfg['window_bars'] - 1
    silence = _silence_codes(model, cfg, device)
    gen = _make_generator(device, args.seed)

    # ── Estilo y contexto iniciales ───────────────────────────────────────
    srcs = [args.input] if args.input else (args.inputs or [])
    if mode in ('sample', 'denoise', 'blend'):
        if not srcs:
            print(f"[compose] El modo '{mode}' requiere --input o --inputs")
            sys.exit(1)
    elif mode == 'sweep':
        if not args.inputs or len(args.inputs) < 2:
            print("[compose] sweep requiere al menos 2 --inputs")
            sys.exit(1)
        srcs = args.inputs
    else:
        print(f"[compose] Modo desconocido: {mode}")
        sys.exit(1)

    enc = []
    for s in srcs:
        _, _, codes = _encode_midi(model, s, cfg, device)
        enc.append((codes, _style_of_codes(model, codes, cfg, silence)))
    ref_codes = enc[0][0] if mode == 'denoise' else None
    if mode == 'blend' and len(enc) > 1:
        w = args.weights or [1.0 / len(enc)] * len(enc)
        s_ = sum(w)
        z_style_np = sum((wi / s_) * z for wi, (_, z) in zip(w, enc))
    else:
        z_style_np = enc[0][1]
    sweep_styles = np.stack([z for _, z in enc], axis=0) if mode == 'sweep' else None
    ctx = _ctx_window(enc[0][0], C, C, silence)         # primeros C compases de la 1.ª referencia

    tension_matrix = _fit_tension(_tension_profile(args.tension, n_bars, tension_dim), tension_dim)
    rm = torch.ones(1, cfg['n_roles'], dtype=torch.bool, device=device)
    role_list = cfg['roles']
    bars_per_role = {role: [] for role in role_list}

    how = ('1 paso (θ)' if one_step else f'{args.steps} rondas (φ)')
    print(f"[compose] Generando {n_bars} compases (modo={mode}, sampler={args.sampler}, {how}"
          f"{f', candidatos={args.candidates}' if args.candidates > 1 else ''}) ...")
    thr, thr_method = None, ''
    for bar_idx in range(n_bars):
        ten = torch.tensor(tension_matrix[bar_idx], device=device).unsqueeze(0)
        if mode == 'sweep':
            alpha = bar_idx / max(n_bars - 1, 1)
            seg   = alpha * (len(sweep_styles) - 1)
            i0    = min(int(seg), len(sweep_styles) - 2)
            lam   = seg - i0
            sty_np = (1 - lam) * sweep_styles[i0] + lam * sweep_styles[i0 + 1]
        else:
            sty_np = z_style_np
        sty = torch.tensor(sty_np, dtype=torch.float32, device=device).unsqueeze(0)

        with torch.no_grad():
            if mode == 'denoise':
                rb = min(bar_idx, ref_codes.size(0) - 1)
                if args.fixed_context:
                    ctx = _ctx_window(ref_codes, rb, C, silence)
                codes = _edit_codes(model, ctx, ten, rm, sty, ref_codes[rb:rb + 1],
                                    args.strength, steps=args.steps, cfg_scale=args.cfg_scale,
                                    temperature=args.temperature, generator=gen)
            else:
                codes = _gen_codes(model, ctx, ten, rm, sty, sampler=args.sampler,
                                   temperature=args.temperature, steps=args.steps,
                                   cfg_scale=args.cfg_scale, candidates=args.candidates,
                                   generator=gen)
            bar_np = model.decode(codes)[0].cpu().numpy()          # (R, H, P) en [0,1]

        if bar_idx == 0:
            thr, thr_method = _resolve_threshold(args, bar_np)
            _diag_first_bar(bar_np, thr, thr_method, quiet=(mode == 'sweep'))
        for ridx, role in enumerate(role_list):
            bars_per_role[role].append(bar_np[ridx])
        ctx = torch.cat([ctx[:, 1:], codes.unsqueeze(1)], 1)       # realimenta los códigos generados
        print(f"\r  Compás {bar_idx + 1}/{n_bars}", end='', flush=True)
    print()

    final_rolls = {r: np.stack(b, axis=0) for r, b in bars_per_role.items() if b}
    n_notes = _rolls_to_midi(final_rolls, cfg, palette, args.output, bpm=args.bpm,
                             threshold=thr, adaptive_per_bar=args.adaptive_per_bar)
    print(f"[compose] MIDI guardado en {args.output}  ({n_notes} notas, umbral={thr:.3f})")
    if n_notes == 0:
        print("[compose] ⚠  ADVERTENCIA: MIDI vacío. Prueba --threshold 0.3, comprueba el "
              "tokenizador con 'reconstruct' o entrena más la fase decision.")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: inspect
# ══════════════════════════════════════════════════════════════════════════════

def _nn_same_file(feats, files):
    """Fracción de fragmentos cuyo vecino más cercano (coseno) es de su misma obra."""
    import numpy as np
    z = feats / np.maximum(np.linalg.norm(feats, axis=1, keepdims=True), 1e-8)
    sim = z @ z.T
    np.fill_diagonal(sim, -np.inf)
    return float((files[sim.argmax(1)] == files).mean())


def _inspect_style(model_dir: Path, data_dir: str, per_file: int = 8,
                   max_files: int = 500):
    """
    Recuperación por obra sobre los ficheros de VALIDACIÓN (misma partición que
    train, si --data-dir es el del entrenamiento): z_style frente a una línea
    base trivial (densidad y registro por rol + clases de altura).
    """
    import numpy as np
    import torch
    device = _device()
    model, cfg = _load_model_and_config(model_dir)
    model.to(device)
    ds = MidiRollDataset(data_dir, roles=cfg['roles'])
    _, va = _file_split(ds.samples)
    C = cfg['window_bars'] - 1
    by_file = {}
    for i in sorted(va):
        path, widx, _ = ds.samples[i]
        if widx % C == 0:                        # fragmentos sin solapamiento
            by_file.setdefault(path, []).append(i)
    z_all, base_all, ids = [], [], []
    for path in sorted(by_file)[:max_files]:
        idx = by_file[path]
        if len(idx) < 2:
            continue
        if len(idx) > per_file:                  # repartidos por toda la obra
            idx = [idx[int(k)] for k in np.linspace(0, len(idx) - 1, per_file)]
        ctx = torch.stack([ds[i]['context'] for i in idx]).to(device)   # (n,R,C,H,P)
        n, R, _, H, P = ctx.shape
        codes = model.encode_bars(ctx.transpose(1, 2).reshape(n * C, R, H, P))
        with torch.no_grad():
            z = _style_net(model).style_from_codes(codes.view(n, C, -1))
        z_all.append(z.float().cpu().numpy())
        roll = (ctx > 0.5).float().cpu().numpy()
        pitch = np.arange(P) + cfg.get('pitch_lo', 0)
        dens = roll.mean((2, 3, 4))
        hist = roll.sum((2, 3))                                          # (n,R,P)
        reg  = (hist * pitch).sum(-1) / np.maximum(hist.sum(-1), 1)
        pc   = np.stack([hist[:, :, pitch % 12 == k].sum((1, 2)) for k in range(12)], 1)
        pc   = pc / np.maximum(pc.sum(1, keepdims=True), 1)
        base_all.append(np.concatenate([dens, reg, pc], 1))
        ids += [len(z_all)] * n
    if len(z_all) < 2:
        print("[inspect] Hacen falta al menos 2 obras de validación con 2 fragmentos "
              "sin solapar cada una.")
        return
    ids  = np.array(ids)
    z    = np.concatenate(z_all)
    base = np.concatenate(base_all)
    base = (base - base.mean(0)) / np.maximum(base.std(0), 1e-8)
    counts = np.bincount(ids)[1:]
    chance = float((counts * (counts - 1)).sum() / (len(ids) * (len(ids) - 1)))
    print(f"\n  Estilo: {len(z_all)} obras de validación, {len(ids)} fragmentos")
    print(f"    Vecino más cercano de la misma obra:")
    print(f"      z_style            : {_nn_same_file(z, ids):.3f}")
    print(f"      línea base trivial : {_nn_same_file(base, ids):.3f}")
    print(f"      azar               : {chance:.3f}")


def cmd_inspect(args):
    import numpy as np

    what = args.what

    if 'npz' in what:
        data_dir = Path(args.data_dir) if args.data_dir else None
        if data_dir is None:
            print("[inspect] --data-dir requerido para --what npz")
        else:
            npz_files = sorted(data_dir.glob('*.npz'))
            if not npz_files:
                print(f"[inspect] No hay .npz en {data_dir}")
            else:
                if args.npz_file:
                    npz_files = [f for f in npz_files if f.stem == args.npz_file]
                files_to_show = npz_files if args.no_roll else npz_files[:5]
                for f in files_to_show:
                    data = dict(np.load(str(f), allow_pickle=True))
                    meta = json.loads(str(data['meta_json'][0]))
                    print(f"\n  {f.name}")
                    print(f"    Compases   : {meta['total_bars']}")
                    print(f"    Ventanas   : {meta['n_windows']}")
                    print(f"    Roles      : {', '.join(meta['roles'])}")
                    if args.no_roll:
                        dens = [float(data[f'roll_{r}'].mean()) for r in meta['roles']
                                if f'roll_{r}' in data]
                        if dens:
                            md = sum(dens) / len(dens)
                            print(f"    Densidad   : {md*100:.1f}%{'  ⚠ DENSO' if md > 0.15 else ''}")
                    else:
                        widx = args.window if args.window >= 0 else meta['n_windows'] + args.window
                        widx = max(0, min(widx, meta['n_windows'] - 1))
                        for role in (args.roles or meta['roles']):
                            key = f'roll_{role}'
                            if key not in data:
                                continue
                            window = data[key][widx]
                            bars_show = min(args.bars_show, window.shape[0])
                            print(f"\n    Piano roll  [{role}]  ventana {widx}  "
                                  f"({bars_show} compases de {window.shape[0]}):")
                            for b in range(bars_show):
                                act = np.where(window[b].sum(axis=0) > 0)[0]
                                row = ('    ·' if len(act) == 0 else
                                       f'    pitches [{act.min()}–{act.max()}]  n_active={len(act)}')
                                print(f"      bar {b}: {row}")

    if 'loss_curve' in what:
        if not args.model_dir:
            print("[inspect] --model-dir requerido para --what loss_curve")
        else:
            hist_path = Path(args.model_dir) / PhaseTrainer.HISTORY_NAME
            if not hist_path.exists():
                print(f"[inspect] No se encontró {hist_path}")
            else:
                with open(hist_path) as f:
                    hist = json.load(f)
                for ph in PHASES:
                    h = hist.get(ph)
                    if not h or not h['val']:
                        continue
                    keys = list(h['val'][0].keys())
                    print(f"\n  Fase «{ph}» ({len(h['val'])} épocas) — val: {', '.join(keys)}")
                    for ep, (tr, vl) in enumerate(zip(h['train'], h['val'])):
                        vs = '  '.join(f"{k}={vl[k]:.4f}" for k in keys[:5])
                        print(f"    ep {ep+1:>4}  train.loss={tr.get('loss', float('nan')):.4f}  val: {vs}")

    if 'style' in what:
        if not (args.model_dir and args.data_dir):
            print("[inspect] --model-dir y --data-dir requeridos para --what style")
        else:
            _inspect_style(Path(args.model_dir), args.data_dir)

    if 'codebook' in what:
        if not (args.model_dir and args.data_dir):
            print("[inspect] --model-dir y --data-dir requeridos para --what codebook")
        else:
            import torch
            device = _device()
            model, cfg = _load_model_and_config(Path(args.model_dir), any_of=())
            model.to(device)
            ds = MidiRollDataset(args.data_dir, roles=cfg['roles'])
            n = min(len(ds), 512)
            xs = torch.stack([ds[i]['x'] for i in range(n)]).to(device)
            codes = model.encode_bars(xs)
            hist = torch.bincount(codes.flatten(), minlength=cfg['codebook_size']).float()
            p = hist / hist.sum()
            ppl = float(torch.exp(-(p * torch.log(p + 1e-10)).sum()))
            recon = model.decode(codes) > 0.5
            tgt = xs > 0.5
            tp = (recon & tgt).sum().float()
            f1 = float(2 * tp / (recon.sum() + tgt.sum()).clamp(min=1))
            print(f"\n  Tokenizador sobre {n} compases:")
            print(f"    Códigos distintos usados : {int((hist > 0).sum())}/{cfg['codebook_size']}")
            print(f"    Perplejidad del codebook : {ppl:.1f}")
            print(f"    F1 de notas (umbral 0.5) : {f1:.4f}")
            print(f"    Códigos por compás N     : {cfg['n_codes']}")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: round-trip
# ══════════════════════════════════════════════════════════════════════════════

def cmd_round_trip(args):
    """
    MIDI → piano roll → MIDI sin pasar por el modelo.

    Útil para aislar la pérdida de información del parser/renderer
    antes de culpar al encoder o al decoder.

    Si round-trip suena mal → el problema está en el parseo MIDI.
    Si round-trip suena bien pero reconstruct suena mal → problema en el codec.
    Si reconstruct suena bien pero compose suena mal → problema en el denoiser.
    """
    import numpy as np

    # Construir cfg mínimo: desde model_config.json o desde args directos
    if args.model_dir:
        config_path = Path(args.model_dir) / 'model_config.json'
        if not config_path.exists():
            print(f"[round-trip] ERROR: no se encontró {config_path}")
            import sys; sys.exit(1)
        with open(config_path) as f:
            cfg = json.load(f)
        print(f"[round-trip] Config cargada desde {config_path}")
        print(f"[round-trip] Roles activos : {cfg.get('roles', ROLES)}")
        n_pitch = cfg.get('n_pitch', 128)
        if n_pitch < 128:
            print(f"[round-trip] Rango de pitch: MIDI {cfg.get('pitch_lo',0)}–"
                  f"{cfg.get('pitch_hi',127)}  ({n_pitch} notas)")
    else:
        disabled     = set(getattr(args, 'disable_roles', None) or [])
        active_roles = [r for r in ROLES if r not in disabled]
        pr           = _pitch_range(getattr(args, 'pitch_range', None))
        pitch_lo     = pr[0] if pr else 0
        pitch_hi     = pr[1] if pr else 127
        n_pitch      = (pitch_hi - pitch_lo + 1) if pr else 128
        cfg = {
            'resolution':   args.resolution,
            'window_bars':  4,
            'roles':        active_roles,
            'n_roles':      len(active_roles),
            'tension_dim':  8,
            'pitch_lo':     pitch_lo,
            'pitch_hi':     pitch_hi,
            'n_pitch':      n_pitch,
        }
        print(f"[round-trip] Config manual: resolution={args.resolution}, "
              f"roles={active_roles}")
        if pr:
            print(f"[round-trip] Rango de pitch: MIDI {pitch_lo}–{pitch_hi}  ({n_pitch} notas)")

    palette = {}
    if args.palette:
        palette = _load_palette(args.palette, cfg)

    print(f"[round-trip] Procesando {args.input} ...")
    rolls = _midi_to_rolls(args.input, cfg)
    if not rolls:
        print("[round-trip] ERROR: no se pudieron extraer rolls del MIDI")
        import sys; sys.exit(1)

    n_bars     = min(r.shape[0] for r in rolls.values())
    resolution = cfg['resolution']
    print(f"[round-trip] Roles: {list(rolls.keys())}  |  "
          f"Compases: {n_bars}  |  Resolución: {resolution}")

    all_vals = np.concatenate([r.flatten() for r in rolls.values()])
    density  = float(all_vals.mean())
    print(f"[round-trip] Densidad media del piano roll: {density*100:.2f}% "
          f"({int(all_vals.sum())} píxeles activos de {len(all_vals)})")

    n_notes = _rolls_to_midi(rolls, cfg, palette, args.output,
                              bpm=args.bpm, threshold=0.5)
    print(f"[round-trip] MIDI guardado en {args.output}  ({n_notes} notas)")
    if n_notes == 0:
        print("[round-trip] ⚠  MIDI vacío — problema en el parser MIDI")
    else:
        print("[round-trip] ✓")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: reconstruct
# ══════════════════════════════════════════════════════════════════════════════

def cmd_reconstruct(args):
    """
    Diagnóstico por etapas (sin generar nada nuevo):
      --stage tokenizer  MIDI → códigos → MIDI. Mide la fidelidad máxima que
                         puede alcanzar cualquier generación (cuello de botella).
      --stage generator  re-enmascara una fracción --strength de los códigos y
                         φ los reconstruye: comprueba que φ ha aprendido.
    Orden de diagnóstico: round-trip (parser) → reconstruct tokenizer →
    reconstruct generator → compose.
    """
    import torch, numpy as np

    model_dir = Path(args.model_dir)
    device = _device()
    need = ('tokenizer', 'masked') if args.stage == 'generator' else ('tokenizer',)
    print(f"[reconstruct] Cargando modelo desde {model_dir} ...")
    model, cfg = _load_model_and_config(model_dir, need=need, any_of=())
    model.to(device)
    palette = _load_palette(args.palette, cfg) if args.palette else {}

    print(f"[reconstruct] Procesando {args.input} ...")
    rolls, bars, codes = _encode_midi(model, args.input, cfg, device)
    n_bars, C = bars.shape[0], cfg['window_bars'] - 1
    print(f"[reconstruct] Roles: {list(rolls.keys())}  |  Compases: {n_bars}  |  "
          f"Resolución: {cfg['resolution']}  |  Etapa: {args.stage}")

    if args.stage == 'generator':
        silence = _silence_codes(model, cfg, device)
        rm  = torch.ones(1, cfg['n_roles'], dtype=torch.bool, device=device)
        sty = torch.tensor(_style_of_codes(model, codes, cfg, silence),
                           device=device).unsqueeze(0)
        tension = _fit_tension(TensionExtractor().extract_bar_vectors(rolls, n_bars),
                               cfg['tension_dim'])
        outs = []
        with torch.no_grad():
            for b in range(n_bars):
                ctx = _ctx_window(codes, b, C, silence)
                ten = torch.tensor(tension[b], device=device).unsqueeze(0)
                outs.append(_edit_codes(model, ctx, ten, rm, sty, codes[b:b + 1],
                                        args.strength, steps=8, cfg_scale=1.0))
        out_codes = torch.cat(outs, 0)
    else:
        out_codes = codes

    probs = model.decode(out_codes).cpu().numpy()                 # (nb, R, H, P)
    thr = args.threshold if args.threshold is not None else 0.5
    pred, tgt = probs > thr, bars > 0.5
    tp = float((pred & tgt).sum())
    prec = tp / max(float(pred.sum()), 1.0)
    rec  = tp / max(float(tgt.sum()), 1.0)
    f1   = 2 * prec * rec / max(prec + rec, 1e-9)
    p90  = float(np.percentile(probs, 90))
    print(f"\n[diag] Fidelidad a nivel de píxel (umbral {thr}):  "
          f"precisión={prec:.3f}  recall={rec:.3f}  F1={f1:.3f}")
    print(f"       p90 de la salida={p90:.4f}  (entrada: {int(tgt.sum())} píxeles activos, "
          f"salida: {int(pred.sum())})")
    if f1 > 0.9:
        print("       ✓  buena fidelidad")
    elif f1 > 0.6:
        print("       ~  fidelidad media — considera --time-stride/--pitch-stride menores, "
              "más --codebook-size o más épocas del tokenizador")
    else:
        print("       ⚠  fidelidad baja — el tokenizador aún no ha convergido o es demasiado comprimido")

    final_rolls = {role: probs[:, ri] for ri, role in enumerate(cfg['roles']) if role in rolls}
    n_notes = _rolls_to_midi(final_rolls, cfg, palette, args.output, bpm=args.bpm, threshold=thr)
    print(f"[reconstruct] MIDI guardado en {args.output}  ({n_notes} notas)")
    if n_notes == 0:
        print("[reconstruct] ⚠  MIDI vacío — prueba --threshold 0.2")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: inpaint
# ══════════════════════════════════════════════════════════════════════════════

def cmd_inpaint(args):
    """
    Rellena los compases vacíos conservando exactos los que tienen notas.
    Los huecos se generan de izquierda a derecha con θ (un paso por compás),
    condicionados en los compases anteriores (conocidos o ya generados).
    Con --resample N se generan N candidatos por hueco y gana el mejor
    según el juez φ. Limitación: no se condiciona en el compás conocido
    posterior al hueco.
    """
    import torch, numpy as np

    model_dir = Path(args.model_dir)
    device = _device()
    print(f"[inpaint] Cargando modelo desde {model_dir} ...")
    need = ['tokenizer', 'decision'] + (['masked'] if args.resample > 1 else [])
    model, cfg = _load_model_and_config(model_dir, need=tuple(need), checkpoint=args.checkpoint)
    model.to(device)
    palette = _load_palette(args.palette, cfg) if args.palette else {}

    print(f"[inpaint] Procesando {args.input} ...")
    rolls, bars, codes_known = _encode_midi(model, args.input, cfg, device)
    n_bars, C = bars.shape[0], cfg['window_bars'] - 1

    known = np.array([bars[b].max() > 0 for b in range(n_bars)])
    n_known, n_empty = int(known.sum()), int((~known).sum())
    print(f"[inpaint] Compases totales: {n_bars}  |  Con notas: {n_known}  |  Vacíos: {n_empty}")
    if n_empty == 0:
        print("[inpaint] ⚠  No hay compases vacíos — nada que rellenar.")
        sys.exit(0)
    if n_known == 0:
        print("[inpaint] ⚠  Todos los compases están vacíos — usa compose en su lugar.")
        sys.exit(1)
    print(f"[inpaint] Mapa (█=notas ░=vacío): {''.join('█' if m else '░' for m in known)}")

    silence = _silence_codes(model, cfg, device)
    kidx = torch.tensor(np.where(known)[0], device=device)
    sty  = torch.tensor(_style_of_codes(model, codes_known[kidx], cfg, silence),
                        device=device).unsqueeze(0)
    tension = _fit_tension(TensionExtractor().extract_bar_vectors(rolls, n_bars),
                           cfg['tension_dim'])
    ten = torch.tensor(tension.mean(axis=0), device=device).unsqueeze(0)
    rm  = torch.ones(1, cfg['n_roles'], dtype=torch.bool, device=device)
    gen = _make_generator(device, args.seed)

    print(f"[inpaint] Generando {n_empty} compases (θ, 1 paso por compás, "
          f"candidatos={args.resample}) ...")
    cur = codes_known.clone()
    with torch.no_grad():
        for b in range(n_bars):
            if known[b]:
                continue
            ctx = _ctx_window(cur, b, C, silence)
            cur[b] = _gen_codes(model, ctx, ten, rm, sty, sampler='jeveration',
                                temperature=args.temperature, candidates=args.resample,
                                generator=gen)[0]
        probs = model.decode(cur).cpu().numpy()                    # (nb, R, H, P)
    probs[known] = bars[known]                                     # los compases conocidos, exactos

    empty_idx = np.where(~known)[0]
    sb = probs[empty_idx[0]]
    print(f"\n[diag] Primer compás generado (bar {empty_idx[0]}):  "
          f"mean={float(sb.mean()):.4f}  max={float(sb.max()):.4f}")

    thr = args.threshold if args.threshold is not None else 0.5
    final_rolls = {role: probs[:, ri] for ri, role in enumerate(cfg['roles'])}
    n_notes = _rolls_to_midi(final_rolls, cfg, palette, args.output, bpm=args.bpm,
                             threshold=thr, adaptive_per_bar=True)
    print(f"\n[inpaint] MIDI guardado en {args.output}  ({n_notes} notas, umbral={thr:.3f})")


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def build_parser():
    parser = argparse.ArgumentParser(
        prog='jeveration_composer',
        description='Composición musical multi-rol en UN paso (técnica Jeveration)',
    )
    sub = parser.add_subparsers(dest='command')
    sub.required = True

    # ── prepare ───────────────────────────────────────────────────────────────
    p_prep = sub.add_parser('prepare', help='MIDI corpus → .npz (mismo formato que diffusion_composer)')
    p_prep.add_argument('--input-dir',   required=True, metavar='DIR')
    p_prep.add_argument('--output-dir',  required=True, metavar='DIR')
    p_prep.add_argument('--resolution',  type=int, default=TICKS_PER_BAR_DEFAULT, metavar='INT',
        help=f'Ticks por compás (default: {TICKS_PER_BAR_DEFAULT})')
    p_prep.add_argument('--window-bars', type=int, default=WINDOW_BARS_DEFAULT, metavar='INT',
        help=f'Compases por ventana (default: {WINDOW_BARS_DEFAULT})')
    p_prep.add_argument('--report',      action='store_true')
    p_prep.add_argument('--enrich',      action='store_true',
        help='Enriquecer el vector de condicionamiento con mscz2vec '
             '(tensión armónica + estabilidad tonal + tonalidad → 23D). '
             'Requiere music21 y mscz2vec. Se desactiva automáticamente si no están disponibles.')
    p_prep.add_argument('--mscz2vec-path', default=None, metavar='FILE', dest='mscz2vec_path',
        help='Ruta al script mscz2vec.py (opcional si está en el PATH o en el mismo directorio)')
    p_prep.add_argument('--enrich-external', action='store_true', dest='enrich_external',
        help='Cargar vector externo .vec junto a cada MIDI (mismo nombre, extensión .vec).')
    p_prep.add_argument('--disable-roles', nargs='+', metavar='ROL', choices=ROLES,
        default=[], dest='disable_roles',
        help=f'Roles a excluir del preprocesado. Valores: {", ".join(ROLES)}.')
    p_prep.add_argument('--pitch-range', type=int, default=None, metavar='N', dest='pitch_range',
        help='Limitar el piano roll a N valores MIDI centrados en Do central (MIDI 60). '
             'Ej: --pitch-range 48 usa MIDI 36–83.')
    p_prep.set_defaults(func=cmd_prepare)

    # ── train ─────────────────────────────────────────────────────────────────
    p_train = sub.add_parser('train',
        help='Entrena tokenizador, modelo enmascarado φ y generador de un paso θ',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=textwrap.dedent("""\
            Entrenamiento en tres fases (--phase all las encadena):
              tokenizer  VQ-VAE de compás (códigos discretos).        --tokenizer-epochs
              masked     φ: modelo enmascarado sobre los códigos.     --epochs
              decision   θ: generador de un paso por distribution
                         matching (+ corrección en el último tramo).  --decision-epochs
            Cada fase guarda <fase>_best.pt, <fase>_last.pt y <fase>_checkpoint.pt;
            --resume reanuda y omite las fases ya completadas.
        """))
    p_train.add_argument('--data-dir',   required=True, metavar='DIR')
    p_train.add_argument('--model-dir',  required=True, metavar='DIR')
    p_train.add_argument('--phase', choices=['all'] + PHASES, default='all',
        help='Fase a entrenar (default: all)')
    p_train.add_argument('--epochs',     type=int,   default=300,
        help='Épocas de la fase masked (default: 300)')
    p_train.add_argument('--tokenizer-epochs', type=int, default=100, dest='tokenizer_epochs',
        help='Épocas de la fase tokenizer (default: 100)')
    p_train.add_argument('--decision-epochs',  type=int, default=50,  dest='decision_epochs',
        help='Épocas de la fase decision (default: 50)')
    p_train.add_argument('--batch-size', type=int,   default=16)
    p_train.add_argument('--lr',         type=float, default=1e-4,
        help='LR de las fases tokenizer y masked (default: 1e-4)')
    p_train.add_argument('--decision-lr', type=float, default=5e-6, dest='decision_lr',
        help='LR de θ y ψ en la fase decision (default: 5e-6, como el paper)')
    p_train.add_argument('--patience',   type=int,   default=50)
    p_train.add_argument('--resume',     action='store_true',
        help='Reanudar desde el último checkpoint de cada fase')
    p_train.add_argument('--seed',       type=int,   default=None)
    p_train.add_argument('--disable-roles', nargs='+', metavar='ROL', choices=ROLES,
        default=[], dest='disable_roles',
        help='Roles a excluir; debe coincidir con el usado en prepare.')
    p_train.add_argument('--style-dim',  type=int,   default=16)
    # tokenizador
    p_train.add_argument('--codebook-size', type=int, default=2048, dest='codebook_size',
        help='Entradas del codebook VQ (default: 2048)')
    p_train.add_argument('--code-dim',   type=int,   default=64, dest='code_dim',
        help='Dimensión de cada código (default: 64)')
    p_train.add_argument('--time-stride', type=int,  default=4, dest='time_stride',
        help='Ticks del compás por celda de código (default: 4)')
    p_train.add_argument('--pitch-stride', type=int, default=8, dest='pitch_stride',
        help='Semitonos por celda de código (default: 8). N = ⌈res/time⌉·⌈pitch/pitch-stride⌉')
    p_train.add_argument('--base-channels', type=int, default=64, dest='base_channels',
        help='Canales base del tokenizador (múltiplo de 8; default: 64)')
    p_train.add_argument('--pos-weight', type=float, default=5.0, dest='pos_weight',
        help='Peso de las notas activas en la BCE del tokenizador (default: 5.0)')
    p_train.add_argument('--decoder-dropout', type=float, default=0.1, dest='decoder_dropout',
        help='Dropout del decoder del tokenizador (default: 0.1)')
    # transformer
    p_train.add_argument('--d-model',    type=int,   default=512, dest='d_model')
    p_train.add_argument('--layers',     type=int,   default=8)
    p_train.add_argument('--heads',      type=int,   default=8)
    p_train.add_argument('--context-dropout', type=float, default=0.2, dest='context_dropout',
        help='Prob. de ocultar el contexto en la fase masked, para poder usar CFG (default: 0.2)')
    # estado aleatorio y fase decision
    p_train.add_argument('--rho',        type=float, default=RHO_DEFAULT,
        help='Prob. de enmascarar cada posición del estado aleatorio ξ (default: 0.6)')
    p_train.add_argument('--sigma',      type=float, default=SIGMA_DEFAULT,
        help='Ruido gaussiano sobre ξ (default: 0.1)')
    p_train.add_argument('--theta-train', choices=['full', 'adapter'], default='full',
        dest='theta_train',
        help='Fase decision: full entrena todo θ (defecto); adapter congela el tronco '
             'transformer de θ (= φ) y entrena solo la entrada ξ y las cabezas')
    p_train.add_argument('--correction-frac', type=float, default=0.25, dest='correction_frac',
        help='Fracción final de la fase decision con corrección guiada (default: 0.25)')
    p_train.add_argument('--correction-weight', type=float, default=1.0, dest='correction_weight',
        help='λ de la pérdida de corrección (default: 1.0)')
    p_train.add_argument('--correction-samples', type=float, default=0.5, dest='correction_samples',
        help='Fracción del batch que recibe corrección (default: 0.5)')
    p_train.add_argument('--correction-rounds', type=int, default=4, dest='correction_rounds',
        help='Rondas con que φ completa las posiciones de baja confianza (default: 4)')
    p_train.add_argument('--cfg-scale',  type=float, default=3.0, dest='cfg_scale',
        help='Guía sin clasificador de φ en la corrección (default: 3.0, como el paper)')
    # contraste de estilo (fase masked)
    p_train.add_argument('--contrast-weight', type=float, default=None, dest='contrast_weight',
        help='λ de la pérdida contrastiva de z_style en la fase masked (default: 0.1; 0 = sin ella)')
    p_train.add_argument('--contrast-temp', type=float, default=None, dest='contrast_temp',
        help='Temperatura de la pérdida contrastiva (default: 0.1)')
    p_train.add_argument('--contrast-min-gap', type=int, default=None, dest='contrast_min_gap',
        help='Compases mínimos entre los inicios de los dos fragmentos (default: los de contexto)')
    # heredados de diffusion_composer: aceptados e ignorados
    p_train.add_argument('--latent-dim',      type=int, default=None, help=argparse.SUPPRESS)
    p_train.add_argument('--diffusion-steps', type=int, default=None, dest='diffusion_steps',
        help=argparse.SUPPRESS)
    p_train.set_defaults(func=cmd_train)

    # ── encode ────────────────────────────────────────────────────────────────
    p_enc = sub.add_parser('encode', help='MIDI referencia → z_style.json')
    p_enc.add_argument('--input',     required=True, metavar='FILE')
    p_enc.add_argument('--model-dir', required=True, metavar='DIR')
    p_enc.add_argument('--output',    metavar='FILE')
    p_enc.set_defaults(func=cmd_encode)

    # ── compose ───────────────────────────────────────────────────────────────
    p_comp = sub.add_parser('compose',
        help='Genera una obra nueva en un paso por compás',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=textwrap.dedent("""\
            Modos de composición (--mode):

              sample    Generación libre condicionada en el estilo de --input.
              denoise   Re-enmascara una fracción --strength de los códigos del
                        input y φ los completa (0 = copia, 1 = libre).
              blend     Interpolación ponderada del estilo de varios MIDIs.
              sweep     Barrido de estilo entre varios MIDIs a lo largo de la obra.

            Muestreo (--sampler):
              jeveration  un forward por compás (defecto); requiere fase decision.
              maskgit     línea base multi-paso con φ (--steps rondas, --cfg-scale).

            Ejemplos:
              compose --model-dir model/ --palette p.json --mode sample --input ref.mid
              compose --model-dir model/ --palette p.json --mode denoise --input ref.mid --strength 0.3
              compose --model-dir model/ --palette p.json --mode sweep --inputs a.mid b.mid --bars 64
              compose --model-dir model/ --palette p.json --input ref.mid --candidates 8
        """))
    p_comp.add_argument('--model-dir',   required=True, metavar='DIR')
    p_comp.add_argument('--palette',     required=True, metavar='FILE')
    p_comp.add_argument('--mode', choices=['sample', 'denoise', 'blend', 'sweep'], default='sample')
    p_comp.add_argument('--bars',        type=int,   default=32)
    p_comp.add_argument('--tension',     default='arch')
    p_comp.add_argument('--output',      default='output.mid')
    p_comp.add_argument('--bpm',         type=float, default=120.0)
    p_comp.add_argument('--temperature', type=float, default=1.0,
        help='Temperatura de muestreo de los códigos (default: 1.0; 0 = argmax)')
    p_comp.add_argument('--steps', '--ddim-steps', type=int, default=8, dest='steps',
        help='Rondas MaskGIT de φ (denoise y --sampler maskgit; default: 8). '
             '--ddim-steps se acepta como alias por compatibilidad.')
    p_comp.add_argument('--eta',         type=float, default=None, help=argparse.SUPPRESS)
    p_comp.add_argument('--strength',    type=float, default=0.7,
        help='[denoise] Fracción de códigos re-generados: 0=copia, 1=libre (default: 0.7)')
    p_comp.add_argument('--input',       metavar='FILE', default=None)
    p_comp.add_argument('--inputs',      nargs='+', metavar='FILE', default=None)
    p_comp.add_argument('--weights',     nargs='+', type=float, default=None)
    p_comp.add_argument('--sampler',     choices=['jeveration', 'maskgit'], default='jeveration',
        help='jeveration: 1 forward (θ); maskgit: multi-paso con φ (default: jeveration)')
    p_comp.add_argument('--candidates',  type=int, default=1,
        help='Candidatos por compás; gana el mejor según el juez φ (default: 1)')
    p_comp.add_argument('--cfg-scale',   type=float, default=3.0, dest='cfg_scale',
        help='Guía hacia el contexto en las rondas de φ (default: 3.0; 1 = sin guía)')
    p_comp.add_argument('--seed',        type=int, default=None,
        help='Semilla para resultados reproducibles')
    p_comp.add_argument('--checkpoint',  choices=['best', 'last'], default='best',
        help='Checkpoint de la fase decision (default: best)')
    p_comp.add_argument('--threshold-pct', type=float, default=None, metavar='FLOAT',
        dest='threshold_pct',
        help='Percentil del umbral adaptativo (opcional; sin él se usa 0.5).')
    p_comp.add_argument('--adaptive-per-bar', action='store_true', dest='adaptive_per_bar',
        help='Umbral por compás: los compases cuyo máximo no alcanza el global usan max×0.5.')
    p_comp.add_argument('--fixed-context', action='store_true', dest='fixed_context',
        help='[denoise] Usar como contexto los compases del MIDI original, no los generados.')
    p_comp.add_argument('--threshold',   type=float, default=None, metavar='FLOAT',
        help='Umbral fijo de binarización (0.0–1.0). Tiene prioridad sobre --threshold-pct.')
    p_comp.set_defaults(func=cmd_compose)

    # ── style-corpus ──────────────────────────────────────────────────────────
    p_sc = sub.add_parser('style-corpus',
        help='Encoda una carpeta de MIDIs y calcula el centroide de estilo')
    p_sc.add_argument('--input-dir',  required=True, metavar='DIR')
    p_sc.add_argument('--model-dir',  required=True, metavar='DIR')
    p_sc.add_argument('--output',     metavar='FILE',
        help='Ruta del .json de salida (default: z_corpus_<carpeta>.json)')
    p_sc.set_defaults(func=cmd_style_corpus)

    # ── transfer ──────────────────────────────────────────────────────────────
    p_tr = sub.add_parser('transfer', help='Transfiere el estilo de un corpus a una canción')
    p_tr.add_argument('--input',      required=True, metavar='FILE', help='MIDI de entrada (estilo A)')
    p_tr.add_argument('--model-dir',  required=True, metavar='DIR')
    p_tr.add_argument('--palette',    required=True, metavar='FILE')
    p_tr.add_argument('--style-from', required=True, metavar='FILE',
        help='Centroide del corpus origen A (.json de style-corpus o encode)')
    p_tr.add_argument('--style-to',   required=True, metavar='FILE',
        help='Centroide del corpus destino B (.json de style-corpus o encode)')
    p_tr.add_argument('--strength',   type=float, default=0.8, metavar='FLOAT',
        help='Desplazamiento de estilo: 0=sin cambio, 1=traslación completa (default: 0.8)')
    p_tr.add_argument('--progressive', action='store_true',
        help='Interpolar progresivamente A→B a lo largo de los compases')
    p_tr.add_argument('--denoise-strength', type=float, default=0.6, metavar='FLOAT',
        dest='denoise_strength',
        help='Fracción de códigos re-generados por compás: 0=copia, 1=libre (default: 0.6)')
    p_tr.add_argument('--steps', '--ddim-steps', type=int, default=8, dest='steps',
        help='Rondas MaskGIT de φ (default: 8; --ddim-steps como alias)')
    p_tr.add_argument('--eta',        type=float, default=None, help=argparse.SUPPRESS)
    p_tr.add_argument('--cfg-scale',  type=float, default=1.0, dest='cfg_scale',
        help='Guía hacia el contexto (default: 1.0 = sin guía, para que mande el estilo)')
    p_tr.add_argument('--temperature', type=float, default=1.0)
    p_tr.add_argument('--seed',       type=int, default=None)
    p_tr.add_argument('--checkpoint', choices=['best', 'last'], default='best')
    p_tr.add_argument('--bpm',        type=float, default=120.0)
    p_tr.add_argument('--threshold-pct', type=float, default=None, metavar='FLOAT',
        dest='threshold_pct')
    p_tr.add_argument('--threshold',  type=float, default=None, metavar='FLOAT')
    p_tr.add_argument('--output',     default='transfer_output.mid', metavar='FILE')
    p_tr.set_defaults(func=cmd_transfer)

    # ── round-trip ────────────────────────────────────────────────────────────
    p_rt = sub.add_parser('round-trip',
        help='MIDI → piano roll → MIDI sin modelo (diagnóstico del parser)')
    p_rt.add_argument('--input',      required=True, metavar='FILE')
    p_rt.add_argument('--model-dir',  default=None,  metavar='DIR',
        help='Si se indica, lee resolución, roles y rango de pitch desde model_config.json.')
    p_rt.add_argument('--resolution', type=int, default=TICKS_PER_BAR_DEFAULT, metavar='INT')
    p_rt.add_argument('--disable-roles', nargs='+', metavar='ROL', choices=ROLES,
        default=[], dest='disable_roles')
    p_rt.add_argument('--pitch-range', type=int, default=None, metavar='N', dest='pitch_range')
    p_rt.add_argument('--palette',    default=None,  metavar='FILE')
    p_rt.add_argument('--output',     default='output_roundtrip.mid', metavar='FILE')
    p_rt.add_argument('--bpm',        type=float, default=120.0)
    p_rt.set_defaults(func=cmd_round_trip)

    # ── inpaint ───────────────────────────────────────────────────────────────
    p_inp = sub.add_parser('inpaint',
        help='Rellena compases vacíos de un MIDI manteniendo los que tienen notas')
    p_inp.add_argument('--model-dir',  required=True, metavar='DIR')
    p_inp.add_argument('--input',      required=True, metavar='FILE',
        help='MIDI con compases vacíos a rellenar')
    p_inp.add_argument('--palette',    default=None,  metavar='FILE')
    p_inp.add_argument('--output',     default='output_inpaint.mid', metavar='FILE')
    p_inp.add_argument('--resample',   type=int, default=1, metavar='INT',
        help='Candidatos por compás vacío; gana el mejor según el juez φ (default: 1; 4-8 mejoran coherencia)')
    p_inp.add_argument('--ddim-steps', type=int, default=None, dest='ddim_steps',
        help=argparse.SUPPRESS)
    p_inp.add_argument('--temperature', type=float, default=1.0)
    p_inp.add_argument('--seed',       type=int, default=None)
    p_inp.add_argument('--checkpoint', choices=['best', 'last'], default='best')
    p_inp.add_argument('--threshold',  type=float, default=None, metavar='FLOAT',
        help='Umbral de binarización (default: 0.5)')
    p_inp.add_argument('--bpm',        type=float, default=120.0)
    p_inp.set_defaults(func=cmd_inpaint)

    # ── reconstruct ───────────────────────────────────────────────────────────
    p_rec = sub.add_parser('reconstruct',
        help='Diagnóstico: MIDI → códigos → MIDI (tokenizador) o re-enmascarado con φ')
    p_rec.add_argument('--model-dir', required=True, metavar='DIR')
    p_rec.add_argument('--input',     required=True, metavar='FILE')
    p_rec.add_argument('--stage',     choices=['tokenizer', 'generator'], default='tokenizer',
        help='tokenizer: encode→decode; generator: φ rellena códigos re-enmascarados')
    p_rec.add_argument('--strength',  type=float, default=0.15,
        help='[generator] Fracción de códigos re-enmascarados (default: 0.15)')
    p_rec.add_argument('--palette',   default=None,  metavar='FILE')
    p_rec.add_argument('--output',    default='output_recon.mid', metavar='FILE')
    p_rec.add_argument('--bpm',       type=float, default=120.0)
    p_rec.add_argument('--threshold', type=float, default=None, metavar='FLOAT',
        help='Umbral fijo de binarización (default: 0.5)')
    p_rec.set_defaults(func=cmd_reconstruct)

    # ── inspect ───────────────────────────────────────────────────────────────
    p_ins = sub.add_parser('inspect', help='Diagnóstico del modelo y los datos')
    p_ins.add_argument('--what', nargs='+', choices=['npz', 'loss_curve', 'codebook', 'style'],
        default=['npz'])
    p_ins.add_argument('--data-dir',   metavar='DIR', default=None)
    p_ins.add_argument('--model-dir',  metavar='DIR', default=None)
    p_ins.add_argument('--file',       dest='npz_file', metavar='NAME', default=None)
    p_ins.add_argument('--window',     type=int, default=0)
    p_ins.add_argument('--bars-show',  type=int, default=4, dest='bars_show')
    p_ins.add_argument('--roles',      nargs='+', metavar='ROL', choices=ROLES, default=None)
    p_ins.add_argument('--no-roll',    action='store_true', dest='no_roll', default=False)
    p_ins.set_defaults(func=cmd_inspect)

    return parser


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    parser = build_parser()
    args   = parser.parse_args()
    args.func(args)
