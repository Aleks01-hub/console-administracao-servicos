# iniciar-agente.ps1 - Sprint 3: sobe o agente do Laboratório Virtual no Windows.
# Uso (PowerShell, sem administrador):
#   .\iniciar-agente.ps1                 inicia agora, em segundo plano (janela oculta)
#   .\iniciar-agente.ps1 -NaInicializacao também cria um atalho na pasta Inicializar do usuário
#   .\iniciar-agente.ps1 -Parar          encerra o agente
# O agente escuta só em 127.0.0.1:9101 (o Debian chega pela NAT em 10.0.2.2:9101).
param([switch]$NaInicializacao, [switch]$Parar)
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$js = Join-Path $dir "agente.js"

function Get-Agente { Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object { $_.CommandLine -like "*agente.js*" } }

if ($Parar) { Get-Agente | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; "Agente parado (PID $($_.ProcessId))." }; return }

$node = (Get-Command node -ErrorAction SilentlyContinue).Source
if (-not $node) { Write-Error "Node.js não encontrado no PATH."; return }

if (Get-Agente) { "Agente já está rodando." }
else {
  Start-Process -FilePath $node -ArgumentList "`"$js`"" -WorkingDirectory $dir -WindowStyle Hidden
  Start-Sleep -Seconds 2
  if (Get-Agente) { "Agente iniciado. Log: $(Join-Path $dir 'agente.log')" } else { Write-Error "O agente não subiu; rode 'node agente.js' para ver o erro." }
}

if ($NaInicializacao) {
  $startup = [Environment]::GetFolderPath("Startup")
  $cmd = Join-Path $startup "agente-laboratorio-n2.cmd"
  Set-Content -Path $cmd -Encoding ASCII -Value "@start `"`" /min `"$node`" `"$js`""
  "Atalho criado: $cmd (o agente sobe sozinho no próximo login)."
}
