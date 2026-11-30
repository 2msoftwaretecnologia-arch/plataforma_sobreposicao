param(
    [string]$Usuario = 'teste',
    [string]$Senha = 'teste'
)

# Recria o usuario de teste como novo (questionario + tour + historico vazio).
# O banco e acessado pelo tunel SSH da porta 5433: rode com o runserver.ps1
# aberto em outro terminal (ele abre o tunel).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
& (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') manage.py resetar_usuario_teste --usuario $Usuario --senha $Senha
