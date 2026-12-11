# SopranosVPN

**VPN por aplicativo (Split-Tunneling WireGuard) open source para Windows.**

O **SopranosVPN** cria um túnel WireGuard isolado apenas para o aplicativo que você escolher (como **Discord**, **Discord PTB**, **Discord Canary** ou qualquer outro `.exe`), mantendo o restante do computador — jogos, navegador, downloads e demais programas — na sua conexão normal, sem perda de velocidade ou aumento de ping.

<p align="center">
  <img src="docs/screenshot_desconectado.png" alt="SopranosVPN Desconectado" width="320" />
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/screenshot_conectado.png" alt="SopranosVPN Conectado" width="320" />
</p>

---

## Para que serve / Uso mais comum

- **Contornar bloqueios ou restrições de rede no Discord** (voz, texto, mídia e chamadas) sem precisar ligar uma VPN no PC inteiro.
- **Evitar lag em jogos online:** enquanto o Discord passa pelo túnel WireGuard, seus jogos continuam saindo direto pela sua internet normal.
- **Uso com qualquer `.exe` do Windows:** basta clicar em **Trocar** e escolher qualquer executável que você queira rotear pela VPN.

---

## Recursos

- **Split-tunneling por processo** usando [sing-box](https://github.com/SagerNet/sing-box) + driver virtual [Wintun](https://www.wintun.net/) (WireGuard).
- **Proteção contra vazamento de DNS e IPv6** para os domínios do Discord (`discord.com`, `discord.gg`, `discordapp.com`, `discordapp.net`, `discord.media`, `discordcdn.com`, `discord.gift`, `discord.new`, `discordstatus.com`, `discord.co`, `dis.gd`).
- **Kill Switch opcional** via Firewall do Windows: se o túnel cair inesperadamente, bloqueia o tráfego de saída do aplicativo escolhido até você reconectar.
- **Modo teste (diagnóstico):** opção para rotear o PC inteiro pela VPN temporariamente para testar a conexão.
- **Segundo plano na bandeja do sistema (System Tray):** ao clicar no `X`, o app minimiza para a bandeja perto do relógio mantendo a VPN conectada. Clique com o botão direito no ícone para conectar/desconectar, abrir o app, ver logs ou encerrar de vez (`Sair de SopranosVPN`).
- **Instalador Windows (`SopranosVPN-Setup.exe`) + versão portátil (`SopranosVPN.exe`)** com opção de iniciar com o Windows minimizado na bandeja e desinstalador registrado em *Aplicativos instalados*.

---

## Como configurar o arquivo `.conf` do Proton VPN (obrigatório)

O SopranosVPN **não** inclui servidores próprios nem chaves embutidas — você usa sua própria conta do **Proton VPN** (funciona inclusive no plano **gratuito**) ou qualquer outro provedor compatível com **WireGuard**:

1. Crie ou acesse sua conta em [account.protonvpn.com](https://account.protonvpn.com/).
2. No menu lateral, vá em **Downloads** → **WireGuard configuration**.
3. Preencha as opções:
   - **Name:** qualquer nome (ex.: `SopranosVPN`)
   - **Platform:** **Windows**
   - **Server:** escolha um servidor (ex.: Free US / NL / JP / MX)
4. Clique em **Create** e depois em **Download** para salvar o arquivo `.conf` (ex.: `wg-US-FREE-19.conf`).
5. Abra o **SopranosVPN**, clique em **Trocar** para selecionar o `Discord.exe` (ou `DiscordPTB.exe` / outro programa) e clique em **Conectar**.
6. Na primeira conexão, selecione o arquivo `.conf` que você baixou do Proton VPN.
   - O arquivo fica salvo apenas localmente em `%APPDATA%\SopranosVPN\proton.conf` e **nunca** é enviado para terceiros.
   - Para trocar de servidor depois, abra **Opções ▾** → **Trocar .conf**.

> **Dica:** se o Discord já estiver aberto quando você conectar, feche-o completamente (inclusive na bandeja do sistema) e abra novamente — ou use o botão **Abrir app** — para que todas as conexões passem pelo túnel.

---

## Segurança e Transparência

Este projeto é **100% open source** sob licença MIT e foi auditado para manter o código limpo e verificável:

- **Sem telemetria, sem webhooks, sem coleta de dados:** o código não envia nenhuma informação pessoal ou de máquina para fora.
- **Verificação criptográfica SHA-256 obrigatória:** na primeira execução, o app baixa versões fixadas de fontes oficiais e valida o hash SHA-256 **após o download** e **antes de cada execução**:
  - `sing-box v1.10.7` (`github.com/SagerNet/sing-box`) — SHA-256 do ZIP: `3561fbbbc0e556159e642567f3643e11bd841c8136bc0a6683a80b94a4e5bde0`
  - `Wintun 0.14.1` (`wintun.net`) — SHA-256 do ZIP: `07c256185d6ee3652e09fa55c0b673e2624b565e02c4b9091c79ca7d2f24ef51` | `wintun.dll`: `e5da8447dc2c320edc0fc52fa01885c103de8c118481f683643cacc3220dafce`
- **Binários protegidos em `C:\Program Files\SopranosVPN\bin`:** diretório protegido por privilégios de administrador, impedindo adulteração por processos sem elevação.
- **Clash API local autenticada:** a comunicação local com o `sing-box` em `127.0.0.1` usa um `secret` aleatório de 48 caracteres hex (`secrets.token_hex(24)`) gerado a cada conexão.
- **Privilégios de Administrador:** necessários exclusivamente para criar a interface virtual Wintun, configurar rotas de rede e gerenciar a regra do Kill Switch no Firewall do Windows.

---

## Como compilar a partir do código-fonte

### Requisitos
- Windows 10 ou 11 (x64)
- Python 3.9+
- 3 arquivos de imagem próprios na pasta do projeto (não versionados no Git):
  - `sopranos_bg.png` (imagem de fundo da janela)
  - `sopranos_logo.png` (ícone do cabeçalho e da bandeja)
  - `sopranos_icon.ico` (ícone da janela e do executável)

### Build automático (gera `.exe` portátil + instalador)
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\build.ps1
```

O script cria um ambiente virtual isolado (`.venv_build`), instala apenas `customtkinter`, `pillow`, `pystray` e `pyinstaller`, e gera:
- `dist\SopranosVPN.exe` (versão portátil)
- `dist\SopranosVPN-Setup.exe` (instalador Windows com desinstalador)

---

## Créditos (projetos open source utilizados)

- [sing-box](https://github.com/SagerNet/sing-box) — core de roteamento e túnel WireGuard
- [Wintun](https://www.wintun.net/) — driver TUN Layer-3 para Windows (WireGuard)
- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) — widgets modernos para Tkinter
- [Pillow](https://python-pillow.org/) — renderização glassmorphism e ícones
- [pystray](https://github.com/moses-palmer/pystray) — ícone na bandeja do sistema

---

## Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais detalhes.
