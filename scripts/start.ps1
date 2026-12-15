$ErrorActionPreference = "Stop"

$projectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $projectRoot

$pythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pythonLauncher) {
    $pythonCommand = $pythonLauncher.Source
    $pythonArguments = @("-3")
} else {
    $pythonLauncher = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonLauncher) {
        throw "Python 3.10+ was not found. Install Python and run npm start again."
    }
    $pythonCommand = $pythonLauncher.Source
    $pythonArguments = @()
}

& $pythonCommand @pythonArguments -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Python 3.10 or newer is required."
}

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
$venvConfig = Join-Path $projectRoot ".venv\pyvenv.cfg"
if (-not (Test-Path $venvConfig)) {
    Write-Host "Creating Python virtual environment..."
    & $pythonCommand @pythonArguments -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create the Python virtual environment."
    }
}

$requirementsPath = Join-Path $projectRoot "requirements.txt"
$requirementsHashPath = Join-Path $projectRoot ".venv\requirements.sha256"
$hashCommand = "import hashlib, pathlib; print(hashlib.sha256(pathlib.Path(r'requirements.txt').read_bytes()).hexdigest())"
$requirementsHash = (& $venvPython -c $hashCommand).Trim()
if ($LASTEXITCODE -ne 0) {
    throw "Could not check the requirements file."
}
$installedHash = if (Test-Path $requirementsHashPath) {
    (Get-Content $requirementsHashPath -Raw).Trim()
} else {
    ""
}

if ($requirementsHash -ne $installedHash) {
    Write-Host "Installing project dependencies..."
    & $venvPython -m pip install -r $requirementsPath
    if ($LASTEXITCODE -ne 0) {
        throw "Could not install dependencies. Check your internet connection and run npm start again."
    }
    Set-Content -Path $requirementsHashPath -Value $requirementsHash -NoNewline
}

Write-Host "Starting the app. Open the Local URL printed below in your browser."
& $venvPython -m streamlit run app.py --server.headless true --server.address 127.0.0.1
