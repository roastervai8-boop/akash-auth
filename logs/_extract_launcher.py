import re, pathlib
src = pathlib.Path("backend/app/page_builder.py").read_text(encoding="utf-8")
start = src.index('LOADER_LAUNCHER_CS = """')
body_start = start + len('LOADER_LAUNCHER_CS = """')
end = src.index('"""', body_start)
content = src[body_start:end]
out = pathlib.Path("sdk-examples/csharp/AkashLauncher.cs")
out.write_text(content, encoding="utf-8", newline="\n")
print("written", out, len(content), "chars")
