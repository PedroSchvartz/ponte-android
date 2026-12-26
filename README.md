# ponte_android

**Controle um celular Android pelo PC — e saiba, ao vivo, quando a tela mudou.**

`ponte` toca, desliza, digita (com acento), lê a tela e, principalmente, **avisa quando a tela mudou
e assentou**, dizendo *o que* mudou — sem `sleep` e sem adivinhar quanto esperar. Também lê o
terminal do celular (logcat) e acusa **crash, ANR, erro e aviso** do app na hora. Feito para
**testar apps no aparelho real** e para **IAs dirigirem o celular** (toda saída tem `--json`).

```text
$ ponte tap-by "Calculadora" --wait --json
{"ok": true, "cmd": "tap-by", "tela": {
  "mudou": true, "assentou": true, "motivo": "assentou", "espera_ms": 1180,
  "pacote": "com.google.android.calculator",
  "alterou": [{"de": "Nenhuma fórmula", "para": "0"}],
  "bbox_tap": [0, 120, 1080, 2400], "print": "prints/vigia_..._001.jpg",
  "logs": {"crash": false, "anr": false, "erros": 0, "avisos": 0}}}
```

## O que tem de diferente

- **`--wait` em toda ação** (`tap`, `swipe`, `key`, `text`, `tap-by`): executa e só devolve quando a
  tela parou de mexer, com o diff de textos (`apareceu` / `sumiu` / `alterou`), a região que mudou
  (já em coordenadas de toque) e um print.
- **`wait --texto "Pronto"` / `--sumir "Carregando"`**: espera um texto na tela — e **aborta se o app
  crashar** (o logcat acusa), em vez de ficar esperando para sempre.
- **`watch`**: ao vivo, uma linha JSON por mudança assentada e por erro/crash do app, mesmo com a tela
  parada. Ideal para um agente (ex.: Monitor do Claude Code) ser acordado só quando algo acontece.
- **Todo listener tem tempo máximo** (`--timeout` ≤ 120 s; `watch`/`log --seguir` ≤ 3600 s).
- **Sensibilidade ajustável**: `--ignorar F` (fração da tela que pode mexer sem contar) e
  `--quieto S` (segundos de quietude para dar por assentado).
- **`log`**: terminal do celular já filtrado — o ruído do sistema some, ficam crash/ANR/erro/aviso.
- Núcleo em Python puro sobre [uiautomator2](https://github.com/openatx/uiautomator2) (MIT); detecção
  de mudança só com Pillow (sem numpy).

## Instalação (2 minutos)

Precisa de **Python 3.10+** (testado em 3.11) e de um celular Android com **Depuração USB**.

```bash
git clone https://github.com/PedroSchvartz/ponte-android.git
cd ponte-android
python -m venv .venv
# Linux/macOS:        source .venv/bin/activate
# Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Preparar o celular (uma vez):**

1. Configurações → Sobre o telefone → toque 7× em "Número da versão" (libera *Opções do desenvolvedor*).
2. Ligue **Depuração USB**, conecte o cabo e **autorize** o computador no aviso que aparece no celular.
3. Confira: `python cli.py devices` deve listar o aparelho como `device`
   (`unauthorized` → autorize no celular; `offline` → reconecte o cabo).

A primeira conexão instala o agente do uiautomator2 no aparelho sozinha (alguns segundos).

## Teste rápido

```bash
python cli.py devices                         # o PC enxerga o aparelho?
python cli.py screenshot                      # salva em prints/
python cli.py key home --wait                 # volta ao início e espera a tela assentar
python cli.py ui --compacto                   # elementos da tela (texto/descrição/id/bounds)
python cli.py tap-by "Configurações" --wait   # toca por texto e vê o que mudou
python cli.py wait --texto "Wi-Fi" --timeout 10
python cli.py watch --seconds 30              # ao vivo; mexa no celular e veja as linhas
python cli.py log --desde 60                  # crash/erro/aviso do último minuto
```

Os **testes unitários rodam sem celular**: `python -m unittest discover -s tests`.
(Windows: o atalho `ponte.cmd` encurta `python cli.py` para `ponte`, usando o `.venv` da pasta.)

## Comandos

| Comando | Para quê |
|---|---|
| `devices` · `connect ip:porta` | listar aparelhos · conectar por Wi-Fi |
| `screenshot [arquivo]` | captura (default em `prints/`) |
| `tap x y` · `swipe x1 y1 x2 y2` · `key back\|home\|enter\|recent…` | agir (aceitam `--wait`) |
| `tap-by "<texto\|descrição\|id>"` | tocar semanticamente (casa texto → descrição → id → "contém") |
| `text "olá, ação"` | digitar (unicode, com acento) · aceita `--wait` |
| `ui [--compacto]` | hierarquia da tela · `--compacto` ≈ 20× menor, com `bounds` já em coords de toque |
| `clipboard` | ler o que foi copiado no celular |
| `wait [--texto X \| --sumir X]` | esperar a tela assentar, ou um texto aparecer/sumir |
| `watch [--seconds N]` | ao vivo: mudanças de tela e eventos de log (JSON por linha) |
| `log [--desde S] [--pacote PKG] [--crashes] [--bruto] [--seguir]` | terminal do celular |
| atalhos | `estado` `volume` `brilho` `tela` `abrir` `fechar` `apps` `url` `wifi` `dados` `bluetooth` `aviao` `girar` `painel` `naoperturbe` — ver a seção abaixo |
| `reset` | reiniciar o agente uiautomator2 travado ("UiAutomationService already registered") |
| `bench` · `mirror` | latência round-trip · espelho da tela via [scrcpy](https://github.com/Genymobile/scrcpy) (instale à parte) |

`--json` em qualquer comando devolve um objeto estável (`ok`, `cmd`, campos, `ms`); em falha,
`{"ok": false, "error": …}` e saída 2. Com vários aparelhos, use `--serial`.

### Atalhos do celular

Os controles que mais se usam, sem decorar comando de adb. Rodam só pelo adb (não sobem o agente:
~0,2 s) e **devolvem o valor real lido de volta**, porque o aparelho pode recusar o pedido.

| Atalho | Exemplos |
|---|---|
| `estado` | tela, app em foco, bateria, volume, brilho, Wi-Fi/dados/bluetooth/avião, rotação — numa chamada |
| `volume` | `volume` (lê) · `volume 50` (%) · `volume up` · `volume mudo` · `--stream toque\|alarme\|chamada` |
| `brilho` | `brilho 30` (%) · `brilho up` · `brilho auto` (0 vira o mínimo: nunca apaga a tela) |
| `tela` | `tela off` · `tela on` · `tela desbloquear` · `tela timeout 300` · `tela manter on` |
| `abrir` / `fechar` | `abrir calculadora` (apelidos: câmera, configurações, telefone, navegador, galeria…) · `abrir com.whatsapp` · `abrir chrome` (trecho único) · `fechar chrome` |
| `apps` | `apps` / `apps google` — pacotes com ícone no launcher |
| `url` | `url https://exemplo.com` |
| `wifi` · `dados` · `bluetooth` · `aviao` | `wifi off` etc. |
| `girar` | `girar auto\|retrato\|paisagem` |
| `painel` | `painel notificacoes\|rapido\|fechar` |
| `naoperturbe` | `naoperturbe on\|off` |

`abrir`, `fechar`, `url`, `tela`, `girar` e `painel` aceitam `--wait` (devolvem o que mudou na tela).

Cuidados embutidos: `wifi off` e `aviao on` **recusam** num aparelho conectado por Wi-Fi (você perderia
o controle; `--forcar` libera); `tela desbloquear` não digita senha — se houver PIN/biometria, avisa
e para; `fechar` nunca apaga dados do app; entradas vão escapadas para o shell do aparelho.

### Como ler o `tela` de um `--wait`

| `motivo` | Significa |
|---|---|
| `assentou` | mudou e parou de mexer — veja `alterou` / `apareceu` / `sumiu` |
| `nada_mudou` | a ação não teve efeito visível (alvo errado? ainda carregando? app morreu? veja `logs`) |
| `mudanca_pequena` | mudou abaixo do piso visual; só a árvore de UI notou (ex.: um dígito digitado) |
| `movimento_continuo` | vídeo/animação/câmera: nunca assenta; decida pelo `print` |

Se vier `crash: true`, o logcat registrou crash/ANR durante a ação. `ui_indisponivel: true` = app sem
árvore de acessibilidade (jogo/canvas): confie no `bbox_tap` e no `print`.

## Usar com uma IA (Claude Code e similares)

A interface das IAs é a própria CLI com `--json` (sem servidor MCP). O laço é
**perceber → agir com `--wait` → ler `tela`**. Em [`skill/ponte-android/`](skill/ponte-android/SKILL.md)
há uma *skill* pronta para o Claude Code (copie a pasta para `~/.claude/skills/`) com o laço, as
armadilhas e a tabela acima; [`CLAUDE.md`](CLAUDE.md) documenta as decisões do motor.

## Limites honestos

- Só **Android** com adb. Sem iOS.
- Movimento contínuo (vídeo, câmera) nunca "assenta": devolve `movimento_continuo` no timeout.
- A barra de status (relógio, bateria) e o `com.android.systemui` são ignorados de propósito.
- O logcat do aparelho é um *ring buffer* (~256 KiB ≈ minutos); só o buffer `crash` guarda mais.
  Deixe o `watch` rodando durante a sessão para não perder nada.
- Latência típica de ~1,5 s por ação com `--wait` (Moto G84): ~0,9 s é o `connect` do uiautomator2 por
  chamada de CLI — `watch`/processo longo evita isso. Validado em um aparelho; outros podem variar.
- `uiautomator2` está fixado em `==3.7.0`.

## Contribuir

Issues e PRs são bem-vindos. Mantenha `python -m unittest discover -s tests` verde e acompanhe
mudança de comportamento com teste.

## Licença

[MIT](LICENSE)
