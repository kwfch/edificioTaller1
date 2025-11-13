from PIL import Image

# Ruta del logo base
logo_path = "app/static/logo.png"

# Crea los tamaños requeridos
sizes = [192, 512]

for size in sizes:
    img = Image.open(logo_path).convert("RGBA")
    img = img.resize((size, size))
    img.save(f"app/static/icons/icon-{size}.png")
    print(f"✅ Icono {size}x{size} creado.")
