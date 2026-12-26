# ponte_android — orientação para agentes

CLI que controla um celular **Android** a partir do PC via
ADB — ver a tela, tocar, deslizar, digitar — para **acelerar o dev e o teste de web
apps** no aparelho real e dar às IAs as mesmas ações que já têm no desktop.

> **Status: v1 (CLI) validado no aparelho + monitor ao vivo (`vigia.py`) validado em `key`/`watch`.** O núcleo (`ponte.py`) + a CLI (`cli.py`, com
> `--json`) cobrem os comandos do v1; o smoke completo passou (2026-06-30). O plano
> completo está em [`planning/plano.md`](planning/plano.md).

## Decisão de arquitetura (resumo)

Camada **fina sobre [`uiautomator2`](https://github.com/openatx/uiautomator2)** (openatx,
MIT) — **não** reimplementar wrappers de `adb`. A lib já entrega tap/swipe/screenshot,
dump da UI (texto/id/bounds), keys, seleção por texto/id e **input unicode** (resolve o
acento do PT-BR, que quebra no `input text` cru). Uma única engine Python (agnóstica de
interface) serve a **CLI** — uso direto e, via `--json`, o acesso das IAs — mais a ponte
para o `video_transcriber`.

O que **não** existe pronto — e é o nosso delta — é a *timeline semântica ao vivo* da
sessão (prints dos momentos de mudança + trilha das ações executadas). Essa parte mora
no `video_transcriber` (ver o **modo online** lá); o `ponte_android` o alimenta.

## Código (v1 — base validada no aparelho)

Layout flat, no estilo do hub (ex. `pdf_para_md`): núcleo + CLI fina + `requirements.txt`.

- **`ponte.py`** — núcleo **agnóstico de interface** (retorna dados, levanta `ErroPonte`,
  nunca imprime/encerra): `listar_dispositivos()`, `conectar_wireless()` e a classe
  `Ponte` (uma conexão uiautomator2 reusável) com `screenshot`/`grab`/`tap`/`swipe`/`key`/
  `text`/`clipboard`/`dump_ui`/`tap_by`/`info`. Screenshot sem nome cai em `prints/`.
  uiautomator2/adbutils entram por import **lazy** — sem a dep, a CLI ainda roda `--help`
  e dá erro amigável apontando o setup. Fora do uiautomator2, `caminho_scrcpy()`/
  `comando_mirror()` montam o comando do **scrcpy** (espelho ao vivo; binário externo).
- **`cli.py`** — casca fina (argparse); cada ação imprime o round-trip em ms. Atalho
  `ponte.cmd` (`ponte <cmd>`) encurta o invólucro; `--json` (envelope `ok`/`cmd`/campos/
  `ms`; erro → `{"ok":false,...}` + saída 2) é a **interface das IAs** (dirigem pelo shell
  sob o allow/prompt de Bash do Claude Code); `--version`. Subcomando `bench` mede a
  latência; `mirror` dispara o **scrcpy** (espelho ao vivo, human-facing). **Sem MCP**
  (decisão 2026-07-02) — a CLI já é a interface das IAs.
- **Validado no aparelho** (2026-06-30): smoke completo passou — incluindo **acento** no
  `text` e leitura do **clipboard** (o IME do uiautomator2 já opera nesse Android; em
  outro aparelho/versão pode reaparecer). `uiautomator2` fixado em `==3.7.0`.

## Monitor ao vivo (`vigia.py`, 2026-12-26)

A IA **não estima espera**: a ferramenta avisa quando a tela mudou **e assentou**.

- **`--wait`** em `tap`/`swipe`/`key`/`text`/`tap-by` (+ `--timeout`): tira baseline, executa a
  ação e **bloqueia até a tela assentar**; o JSON traz `tela`: `mudou`, `assentou`, `motivo`
  (`assentou`/`nada_mudou`/`mudanca_pequena` = abaixo do piso visual, só a UI notou/`movimento_continuo`), `espera_ms`, `bbox_tap` (onde mudou, **já em
  coords de toque** — corrige a escala 900×2000→1080×2400), `pacote`, `apareceu`/`sumiu` (textos
  da UI; texto longo truncado) e `print` (jpg da tela final, só se mudou).
- **`wait`**: o mesmo, sem ação (esperar carregamento). **`ui --compacto`**: elementos
  (`t`/`d`/`id`/`b`/`c`) em vez do XML cru (~20× menor).
- **`watch`** (ao vivo): 1 linha JSON por mudança assentada (`inicio` · `assentou` ·
  `movimento_continuo` · `fim`). Rodar com **Monitor** (ou background) para a IA ser acordada a
  cada evento. `causa` = a última ação da CLI nos 3 s anteriores (trilha `prints/acoes.jsonl`) ou
  `"externa"` (mudou sozinha: notificação, carregamento).
- **Todo listener tem tempo máximo** (um app que crasha não pode prender a sessão): `--timeout`
  (`--wait`/`wait`) limitado a **120 s** (default 8 s), `watch --seconds`/`log --seguir --seconds` a
  **3600 s** (default 300 s; nunca "até Ctrl-C"). Pedido acima do teto → reduz e avisa em stderr
  (`vigia.limitar`).
- **`--ignorar F`** (fração 0<F<1 da tela que pode mexer sem contar; default 0,02) e **`--quieto S`**
  (quietude para assentar, ≥0,1 s; default 0,5) em `tap`/`swipe`/`key`/`text`/`tap-by`/`wait`/`watch`
  → `piso=`/`min_gap=` do `Vigia`. Fora da faixa → erro claro antes de tocar no aparelho. Use `--ignorar`
  maior numa tela com animação pequena constante (spinner, cursor).
- **`wait --texto TXT` / `wait --sumir TXT`** (exclusivos): espera o texto aparecer/sumir; JSON sob
  `espera` = `achou`, `motivo` (`achou`/`sumiu`/`timeout`/`crash`), `espera_ms`, `logs`, `crash`. `ok:true`
  mesmo em timeout/crash — **o `motivo` informa**. Se o app crashar no meio, para na hora.
- **Terminal do celular (logcat):** os relatórios de `--wait`/`wait` ganham `logs` (`crash`, `anr`,
  `erros`, `avisos`, `linhas[]`, via `logcat.ler`) e `crash:true` quando houve. `watch` também emite
  `{"ev":"log","tipo":crash|anr|erro|aviso,...}` (thread à parte; `fim` só depois dela parar).
  **`ponte log`**: resumo classificado dos últimos `--desde SEG` (default 60; implementado com
  `logcat -T <hora do aparelho − SEG>`), `--nivel` (default W), `--pacote PKG` (inclui os erros/avisos
  do app pelo pid; sem ele só valem crash/ANR e tags de runtime como flutter/chromium), `--crashes`
  (só o buffer `crash`, guarda histórico por mais tempo), `--bruto` (últimas `--linhas`, sem classificar),
  `--seguir` (JSONL até `--seconds`). **Limite honesto:** o logcat é um ring buffer (~256 KiB ≈ minutos);
  o que já saiu dele não volta (o buffer `crash` dura mais). Para não perder nada, deixe `watch` rodando
  durante a sessão.
- Motor: Pillow puro (a venv **não tem numpy nem pip**), reaproveitando o **desenho** do
  `video_transcriber/stream_selector` (fração suja + piso 0,02 + histerese `min_gap` 0,5 s).
  Ignora a barra de status (4% do topo) e o `com.android.systemui` no diff (relógio/bateria).
- **Diff de textos** (`diff_ui`): `alterou` = mesmo elemento (id + posição) com texto novo (campo
  digitado, contador; `so_digitos` marca relógio/data) — é o que pega "digitei 7 e já existe um
  botão 7"; `apareceu`/`sumiu` = rótulos sem par, de cima para baixo; acima de 60 itens o total
  real vem em `*_total` (nunca corta em silêncio). Dump da UI falhou → `ui_indisponivel: true`
  (ausência de `apareceu` ≠ "igual").
- `tap-by` casa texto → descrição → id → "contém" (1º elemento). `ponte reset` reinicia o agente
  uiautomator2 travado ("UiAutomationService already registered").
- **Skill:** `skill/ponte-android/` (copie para `~/.claude/skills/`) (disparo medido 2026-12-26: 2/2 positivas, 0 na
  negativa, via `claude -p` em pasta alheia — amostra pequena).
- **Cobertura no aparelho (2026-12-26, Moto G84):** `key`/`tap`/`tap-by`/`swipe`/`text --wait`,
  `wait`, `watch` pelo Monitor (incl. `causa=externa` ao abrir a câmera). **Só por teste unitário:**
  `movimento_continuo` (a câmera ficou estável) e `ui_indisponivel` (nenhum app sem acessibilidade
  testado).
- **Otimizacao medida do `--wait` (2026-12-26, Moto G84, 12 acoes recent/home por lote):** mediana
  ~2035 -> ~1550 ms (min 1755 -> 1415), saida identica (0 difs em 3+3 lotes, numeros do relogio
  normalizados). Feito: (1) dump da UI de baseline em paralelo com o `grab`; (2) dump final iniciado
  no 1o quadro quieto (escondido atras do `min_gap`), e reaproveitado como baseline no `observar`.
  Medido e **descartado**: `screencap` cru (3,5 s) e PNG via adb (0,5 s) vs `d.screenshot` (~160 ms);
  manter o agente vivo (atexit/nohup nao sobrevive: o `app_process` morre com a sessao do adb; `connect`
  fica ~0,9 s por chamada de CLI, e isso so some com `watch`/processo longo); CPU (reduzir/diff/parse)
  <5%. Resta: `espera_ms` ~1,2-1,4 s e dominado pela animacao + `min_gap` 0,5 s (mudar = trocar
  comportamento, nao otimizacao). **Nao medido:** outro aparelho, telas pesadas, CLI cold start total.
- **Listeners com teto + logcat (2026-12-26):** todo listener tem tempo maximo (`vigia.limitar`: `--timeout` ≤120 s,
  `watch`/`log --seguir` ≤3600 s, default 300 s). `wait --texto/--sumir` sai por `achou|sumiu|timeout|crash` — um
  crash no logcat encerra a espera em segundos (verificado no aparelho: crash sintético em ~4 s, listener saiu em 3,7 s
  em vez de 30 s). `--wait` e `wait` trazem `logs`; `watch` emite `ev:"log"`. Verificado com linhas sintéticas via
  `log -p e` (`flutter`, `AndroidRuntime`); **não** testado com crash real de app. Latência do `--wait` intacta
  (mediana ~1,5–1,6 s). Ruído de sistema (`avc: denied`, `libc`) é filtrado por pid do app/tags de runtime.
- **Atalhos (`atalhos.py`, 2026-12-26):** `estado`, `volume`, `brilho`, `tela`, `abrir`/`fechar`/`apps`/`url`, `wifi`/`dados`/
  `bluetooth`/`aviao`, `girar`, `painel`, `naoperturbe`. Rodam por `ponte.Shell` (só adb, sem subir o uiautomator2); `--wait`
  (nos que mexem na tela) usa o `Ponte` completo. Registro único `atalhos.REGISTRO` → a CLI gera os subcomandos dele.
  **Sempre lê de volta** e reporta o valor real: no Moto G84/Android 15 `cmd media_session volume --set` aceita e IGNORA
  (achado ao verificar no aparelho); `cmd audio set-volume <stream> <n>` funciona, com `media_session` como fallback.
  Guardas: `wifi off`/`aviao on` recusam com adb sem fio (`--forcar`); `tela desbloquear` não digita credencial; entrada
  validada (`_PKG`) ou `shlex.quote`. **Verificado no aparelho:** estado, volume (↑↓/%/stream), brilho (%/auto), apps,
  abrir (apelido/pacote/trecho/ambíguo/inexistente) `--wait`, painel, fechar, tela off/desbloquear (com PIN: recusa certo).
  **Só teste unitário:** wifi/dados/bluetooth/aviao, girar, naoperturbe, url, tela timeout/manter.
- **Limites conhecidos:** movimento contínuo (vídeo/animação) nunca assenta → devolve
  `movimento_continuo` no timeout; latência no Moto G84: assentar ≈ 0,9–2 s por transição
  (grab ~140 ms/frame ≈ 6 fps). Testes: `.venv\Scripts\python.exe -m unittest discover -s tests` (55 em 2026-12-26; `tests/test_cli.py` cobre flags/teto/hora do log).
- **Decisão:** não importamos o `OnlineSelector` (traz numpy/imagehash e dedup de frames que aqui
  não servem); copiamos só a ideia. Se a calibração EMA fizer falta (tela com animação constante),
  trazê-la de lá em vez de reinventar.

## Como uma IA dirige o aparelho

Laço perceber→agir, tudo com `--json`: `screenshot` (ou `ui --compacto`) → decidir →
`tap-by`/`tap`/`swipe`/`text`/`key` **com `--wait`** (devolve a tela já assentada e o que mudou) → repetir. Prefira
`tap-by "<texto|id>"` (semântico, estável) a `tap x y` (frágil a resolução/layout).
Cheque `ok` no retorno; em erro, leia `error`. `clipboard` lê o que o app copiou.

## Não-objetivos

- **iOS** (sem equivalente ao adb).
- **Reimplementar o espelhamento** → `ponte mirror` **dispara o `scrcpy`** (wrap); não
  reescrevemos o stream.
- **Celular controlando o PC** (era a ideia inicial; descartada).
- **Servidor MCP** — as IAs usam a CLI (`--json`) sob as permissões do Claude Code
  (decisão de 2026-07-02).
