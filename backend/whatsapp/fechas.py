"""Los días, escritos como en un mensaje."""
DIAS = {"ES": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
        "EN": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}
MESES = {"ES": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                "noviembre", "diciembre"],
         "EN": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December"]}


def dia_corto(d, idioma="ES"):
    """«domingo 17 de enero» o «Sunday 17 January»."""
    return f"{DIAS[idioma][d.weekday()]} {d.day} {'de ' if idioma == 'ES' else ''}{MESES[idioma][d.month - 1]}"


def dia(d):
    return f"{dia_corto(d)} de {d.year}"
