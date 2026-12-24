from pathlib import Path
import io
import tarfile
import sys

root = Path(__file__).resolve().parents[1]
patterns = ['app/**/*.py', 'web/index.html', 'web/app.js', 'web/style.css', 'requirements.txt', 'install-ubuntu.sh', 'data/seed/knowledge_points.json', 'data/seed/dependencies.json', 'data/seed/test_questions.json', 'data/seed/textbook_physics_b[12].md']
with tarfile.open(sys.argv[1], 'x:gz') as archive:
    for pattern in patterns:
        files = list(root.glob(pattern))
        assert files, pattern
        for file in files:
            blob = file.read_bytes().replace(b'\r\n', b'\n')
            entry = tarfile.TarInfo(file.relative_to(root).as_posix())
            entry.size = len(blob)
            archive.addfile(entry, io.BytesIO(blob))
