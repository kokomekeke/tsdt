$Env:REMOTE_ARTIFACTS="\\10.1.1.142\LargeShare\temp\pipelines\scg"

New-Item -ItemType Directory -Path $Env:REMOTE_ARTIFACTS -Force

# a fresh checkout has no vcpkg_installed, the snapshot on the share takes the place of
# vcpkg install. files already there are overwritten, nothing is deleted. robocopy exits
# with 8 or more on a failure
robocopy "\\10.1.1.142\LargeShare\temp\3rdparty\scg_vcpkg_deps\vcpkg_installed" vcpkg_installed /E /NFL /NDL /NJH /NP
if ($LASTEXITCODE -ge 8) {
    exit $LASTEXITCODE
}

python tools\build.py --archive msvc-release-usrp
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

# the archive names start with the utc time, so the last one by name is the one just made
$archive = Get-ChildItem package\*_msvc-release-usrp.zip | Sort-Object Name | Select-Object -Last 1
Move-Item -Path $archive.FullName -Destination $Env:REMOTE_ARTIFACTS -Force
