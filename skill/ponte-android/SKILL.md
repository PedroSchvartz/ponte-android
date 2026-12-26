---
name: ponte-android
description: Dirigir e observar um celular Android físico pelo PC com a ferramenta `ponte` (este repositório) — ver a tela, tocar, deslizar, digitar, esperar a tela assentar e ser avisado ao vivo quando ela mudar, com crash/erro do logcat. Use ao testar app/web app no aparelho, navegar telas do celular, tirar print do aparelho, "abre no celular", "testa no aparelho", "o que apareceu na tela", "espera carregar", ou quando precisar saber QUANDO a tela mudou em vez de estimar um sleep. NÃO é para iOS, nem para emulador sem adb, nem para controlar o PC.
---

# ponte-android — dirigir o celular com a tela avisando quando mudou

*Medições feitas num Moto G84 (2026-12-26); em outro aparelho os tempos mudam.*

Nunca estime espera. O `ponte` mede quando a tela **mudou e assentou** e diz **o que mudou**.
Use isso em vez de `sleep` + screenshot.

## Como chamar

```
cd <pasta do repositório> && .venv/bin/python cli.py <cmd> --json     # Windows: .venv\Scripts\python.exe
```
Um aparelho conectado basta (`--serial` só se houver mais). Sempre `--json`; cheque `ok` e, em erro,
leia `error`. Não escreva `adb` à mão — o fluxo é pela ponte.

## O laço

1. **Perceber:** `ui --compacto` (elementos `t`=texto, `d`=descrição, `id`, `b`=bounds de toque,
   `c`=clicável) — barato e exato. `screenshot` só quando o visual importa (layout, cor, imagem).
2. **Agir com `--wait`:** `tap-by "<texto|descrição|id>"` (preferido) · `tap x y` · `swipe` ·
   `key` · `text "acentuado ok"`. `--timeout S` se a tela demora (default 8 s, **teto 120 s**: nenhum listener espera para sempre).
   `--ignorar F` (fração da tela, default 0,02) sobe se há animação pequena constante; `--quieto S` (default 0,5).
   Para esperar um texto específico: `wait --texto "Pronto"` / `wait --sumir "Carregando"` (aborta se o app crashar).
3. **Ler `tela`** do retorno e decidir (tabela abaixo). Repita.

## Ler o `tela`

| Campo / `motivo` | O que significa | O que fazer |
|---|---|---|
| `assentou` | mudou e parou de mexer | leia `alterou`/`apareceu`/`sumiu`; siga |
| `nada_mudou` | a ação não teve efeito visível | **não repita às cegas**: `ui --compacto`/`screenshot` e ache o porquê (alvo errado, foco, tela ainda carregando) |
| `mudanca_pequena` | mudou abaixo do piso visual; só a árvore de UI notou | normal ao digitar; confira `alterou` |
| `movimento_continuo` | vídeo/animação/câmera: nunca assenta | decida pelo `print`/UI; não espere mais |
| `ui_indisponivel: true` | app sem árvore de acessibilidade (jogo, canvas) | `apareceu`/`sumiu` **ausentes ≠ iguais**; use `bbox_tap` + `print` (veja a imagem) |

- **`alterou`** = mesmo elemento com texto novo (campo digitado, contador). `so_digitos: true` ⇒
  provável relógio/data/temperatura: ignore.
- **`apareceu`/`sumiu`** = rótulos sem par, de cima para baixo. Se vier `*_total`, a lista foi
  cortada em 60 — o total real está lá; peça `ui --compacto` para ver o resto.
- **`bbox_tap`** = onde mudou, **já em coordenadas de toque**. `print` só existe se mudou.
- `ms`/`espera_ms` incluem o tempo da própria ação (~0,9–2 s por transição no Moto G84).

## Observar ao vivo (`watch`)

Para quando algo pode mudar **sozinho** (carregamento, notificação, app em segundo plano): rode
`ponte watch` no **Monitor** — 1 linha JSON por mudança assentada, com `causa` (a última ação da
CLI nos 3 s anteriores, ou `"externa"`). **Filtre sem esconder:** no comando do Monitor, imprima
`len(apareceu)`/`len(sumiu)` junto com os itens, nunca um `[:N]` mudo (já perdemos "Google/Play
Store" assim). Termina sozinho em `--seconds` (default 300, teto 3600). Também emite `{"ev":"log","tipo":
crash|anr|erro|aviso,...}` do terminal do celular — crash/erro do app acorda você.

## Terminal (logcat)

`--wait`/`wait` trazem `logs` (`crash`,`anr`,`erros`,`avisos`,`linhas`) e `crash:true`: **cheque antes de
concluir que "nada mudou"** — o app pode ter morrido. `wait --texto` devolve `motivo`
(`achou`/`sumiu`/`timeout`/`crash`) com `ok:true` sempre. Leitura geral: `ponte log [--desde SEG]
[--pacote PKG] [--crashes] [--bruto] [--seguir]`. Limite: o logcat é ring buffer (~minutos; o buffer
`crash` dura mais) — rode `watch` na sessão para não perder nada.

## Atalhos do celular (sem adb à mão)

`estado` (tela, app em foco, bateria, volume, brilho, redes — 1 chamada) · `volume [up|down|mudo|0-100]` ·
`brilho [up|down|auto|0-100]` · `tela on|off|desbloquear|timeout S` · `abrir <apelido|pacote|trecho>` · `fechar <app>` ·
`apps [filtro]` · `url <https://…>` · `wifi|dados|bluetooth|aviao on|off` · `girar auto|retrato|paisagem` ·
`painel notificacoes|rapido|fechar` · `naoperturbe on|off`. Todos devolvem o **valor real lido de volta** (o aparelho pode
recusar). `abrir/fechar/url/tela/girar/painel` aceitam `--wait`. Antes de `abrir`, `ponte apps <filtro>` acha o pacote.
`wifi off`/`aviao on` recusam em adb sem fio (`--forcar`); `tela off` num aparelho com PIN **tranca** o celular e `tela
desbloquear` não digita senha: não apague a tela sem necessidade.

## Armadilhas já pagas

- **Escala:** o `screenshot` sai 900×2000 e a tela real é 1080×2400 — **×1,20** se for tocar por
  coordenada lida do print. Use `bbox_tap` ou `b` do `ui` (já em coords de toque).
- **`tap-by`** casa texto → descrição → id → "contém", e toca o **primeiro**; seja específico.
  Rótulos têm espaços ("  Pesquisar apps"): o "contém" cobre.
- **Agente travado** ("UiAutomationService already registered"): `ponte reset`, repita.
- **`screenshot`** às vezes solta `RemoteDisconnected`: repita após um instante.
- **Ação irreversível no aparelho real** (enviar mensagem, comprar, apagar, mudar configuração):
  confirme com o usuário antes — é o celular dele, com as contas dele.
- `text` não diz se havia campo em foco: confira `alterou`; `nada_mudou` = ninguém recebeu.
- A barra de status (relógio/bateria) é ignorada de propósito; o `com.android.systemui` fica fora
  do diff. Notificação que só apareça ali não gera evento.

## Fronteira

Só Android com adb. iOS, controle do PC e espelho humano (`ponte mirror`, scrcpy) ficam fora do
laço. Detalhes e decisões do motor: `CLAUDE.md` na raiz do repositório.
