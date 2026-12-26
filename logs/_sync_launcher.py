import pathlib, re
pb = pathlib.Path("backend/app/page_builder.py")
src = pb.read_text(encoding="utf-8")
cs = pathlib.Path("sdk-examples/csharp/AkashLauncher.cs").read_text(encoding="utf-8")
start = src.index('LOADER_LAUNCHER_CS = """')
body_start = start + len('LOADER_LAUNCHER_CS = """')
end = src.index('"""', body_start)
# The generator string is a plain (non-f) string: it must not contain """ runs.
assert '"""' not in cs, "triple quote in launcher would break the generator string"
new = src[:body_start] + cs + src[end:]
pb.write_text(new, encoding="utf-8", newline="\n")
print("synced", len(cs))
