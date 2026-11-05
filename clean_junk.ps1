Write-Host "--- Cleaning Up Junk Files from Orbit Directory ---" -ForegroundColor Cyan

# 1. Delete temporary test Python scripts
$py_junk = @(
    "auto_secure.py", "check_layout.py", "check_layout_real.py", "deep_search.py", 
    "diag-Copy.py", "dynamic_final_test.py", "find_bugs.py", "fix_all.py", 
    "fix_double_layout.py", "fix_double_shell.py", "fix_exact_layout.py", 
    "fix_font_permanent.py", "fix_gemini_model.py", "fix_pdf_design.py", 
    "fix_pdf_final.py", "fix_pdf_only.py", "fix_root_layout.py", "fix_router.py", 
    "fix_shell.py", "fix_table.py", "fix_topbar.py", "force_fix.py", "master_deploy.py", 
    "master_fail_test.py", "nuclear_fix.py", "regen_test_files.py", "run_final_test.py", 
    "run_full_diagnostic.py", "safe_fix_router.py", "strip_bom_only.py", 
    "test_*.py", "auto_fix*.py", "fix_*.py", "check_*.py"
)

foreach ($file in $py_junk) {
    if (Test-Path $file) {
        Remove-Item -Path $file -Force
    }
}
Write-Host "[OK] Deleted temporary Python test scripts."

# 2. Delete Test PDFs and Logs
$pdf_junk = @(
    "FAIL_TEST_REPORT.pdf", "real_invoice.pdf", "real_packing.pdf", "real_bl.pdf",
    "diagnostic_test.pdf", "error.log", "PART_1_CODE.txt", "PART_2_CODE.txt", 
    "PART_3_CODE.txt", "PART_4_CODE.txt", "PART_5_CODE.txt", "PART_6_CODE.txt"
)

foreach ($file in $pdf_junk) {
    if (Test-Path $file) {
        Remove-Item -Path $file -Force
    }
}
Write-Host "[OK] Deleted temporary PDFs and Logs."

# 3. Delete temporary test folders
$folders_junk = @("test_files", "REQUESTED_FILES")
foreach ($folder in $folders_junk) {
    if (Test-Path $folder) {
        Remove-Item -Path $folder -Recurse -Force
    }
}
Write-Host "[OK] Deleted temporary test folders."

Write-Host "`n--- CLEANUP COMPLETE ---" -ForegroundColor Green
Write-Host "Aap ka folder ab saaf ho gaya hai. Ab aap GitHub par push kar sakte hain." -ForegroundColor Yellow
