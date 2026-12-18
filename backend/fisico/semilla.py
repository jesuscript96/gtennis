"""Primer borrador de los catálogos (17/12/2026), para que el fisio y Josep
lo corrijan en Excel. Lo carga la migración 0002; después manda lo que se
cargue con `cargar_catalogo_fisico`.

Lesiones: zona → tejido → estructura, tomando como base la clasificación del
consenso del COI de 2020 y su extensión para el tenis (ITF, Verhagen et al.,
BJSM 2021), recortada a lo que se ve en una academia.
Movilidad: cinco tests de EJEMPLO con pesos inventados; los de verdad los da
el fisio. Pruebas físicas: las de la hoja «Copia test» de Josep Mari.
"""

M, T, A, H, O = "MUSCULO", "TENDON", "ARTICULACION", "HUESO", "OTRO"

# (código, nombre, con lado, {tejido: [estructuras]})
ZONAS = [
    ("cabeza", "Cabeza y cara", False, {
        H: ["Nariz o cara (fractura)"],
        O: ["Golpe en la cabeza (posible conmoción)", "Ojo (golpe de pelota)", "Herida en la cara"],
    }),
    ("cuello", "Cuello", False, {
        M: ["Musculatura del cuello (contractura, tortícolis)"],
        A: ["Articulaciones cervicales"],
        O: ["Nervio (dolor que baja al brazo)"],
    }),
    ("hombro", "Hombro", True, {
        M: ["Deltoides", "Trapecio", "Pectoral", "Dorsal ancho", "Músculos de la escápula (romboides, serrato)"],
        T: ["Manguito rotador: supraespinoso", "Manguito rotador: infraespinoso y redondo menor",
            "Manguito rotador: subescapular", "Bíceps (porción larga)"],
        A: ["Glenohumeral (inestabilidad o luxación)", "Labrum (rodete)", "Acromioclavicular"],
        H: ["Clavícula", "Húmero (cabeza)", "Escápula"],
        O: ["Discinesia escapular (control de la escápula)", "Bursitis subacromial"],
    }),
    ("brazo", "Brazo", True, {
        M: ["Bíceps", "Tríceps"],
        H: ["Húmero (fractura por estrés)"],
    }),
    ("codo", "Codo", True, {
        T: ["Epicondíleos (codo de tenista, parte de fuera)", "Epitrocleares (parte de dentro)",
            "Tríceps (inserción)", "Bíceps (inserción en el codo)"],
        A: ["Ligamento colateral interno (cubital)", "Ligamento colateral externo", "Cartílago (osteocondritis)"],
        H: ["Olécranon", "Epitróclea (zona de crecimiento)"],
        O: ["Nervio cubital"],
    }),
    ("antebrazo", "Antebrazo", True, {
        M: ["Flexores (cara de dentro)", "Extensores (cara de fuera)"],
        T: ["Tendones del antebrazo (síndrome de intersección)"],
        H: ["Cúbito", "Radio"],
    }),
    ("muneca", "Muñeca", True, {
        T: ["Extensor cubital del carpo (lado del meñique)", "Flexor cubital del carpo",
            "De Quervain (lado del pulgar)", "Flexores de la muñeca", "Extensores de la muñeca"],
        A: ["Fibrocartílago triangular (FCT)", "Ligamento escafolunar", "Esguince de muñeca (otros ligamentos)"],
        H: ["Escafoides", "Ganchoso (gancho)", "Radio (extremo de la muñeca)", "Cúbito (extremo de la muñeca)"],
        O: ["Ganglión", "Nervio (túnel carpiano)"],
    }),
    ("mano", "Mano y dedos", True, {
        T: ["Flexores de los dedos (poleas)", "Extensores de los dedos"],
        A: ["Dedo (esguince o luxación)", "Pulgar (ligamento colateral)"],
        H: ["Metacarpianos", "Falanges"],
        O: ["Ampollas y piel"],
    }),
    ("pecho", "Pecho y costillas", True, {
        M: ["Pectoral", "Intercostales", "Serrato"],
        A: ["Unión de la costilla con el esternón"],
        H: ["Costilla (fractura por estrés)", "Esternón"],
    }),
    ("abdomen", "Abdomen", True, {
        M: ["Recto abdominal", "Oblicuos"],
        O: ["Hernia abdominal"],
    }),
    ("dorsal", "Espalda (zona dorsal)", False, {
        M: ["Paravertebrales dorsales", "Romboides y trapecio medio"],
        A: ["Articulaciones dorsales y costovertebrales"],
        O: ["Dolor dorsal sin causa clara"],
    }),
    ("lumbar", "Zona lumbar", False, {
        M: ["Paravertebrales lumbares", "Cuadrado lumbar"],
        A: ["Disco (protrusión o hernia)", "Articulaciones facetarias", "Sacroilíaca"],
        H: ["Espondilólisis (fractura por estrés de la vértebra)", "Vértebra (otra)"],
        O: ["Lumbalgia sin causa clara", "Ciática (nervio)"],
    }),
    ("cadera", "Cadera, ingle y glúteo", True, {
        M: ["Aductores", "Psoas y flexores de la cadera", "Glúteo mayor", "Glúteo medio", "Piriforme"],
        T: ["Aductores (inserción en el pubis)", "Glúteo medio (tendinopatía)", "Psoas"],
        A: ["Labrum de la cadera", "Choque femoroacetabular"],
        H: ["Pubis (osteopatía de pubis)", "Pelvis (zona de crecimiento)"],
        O: ["Hernia inguinal", "Bursitis trocantérea"],
    }),
    ("muslo", "Muslo", True, {
        M: ["Isquiotibiales: bíceps femoral", "Isquiotibiales: semitendinoso y semimembranoso",
            "Cuádriceps: recto anterior", "Cuádriceps: vastos", "Aductores"],
        T: ["Isquiotibiales (inserción de arriba)"],
        H: ["Fémur (fractura por estrés)"],
        O: ["Golpe (bocadillo)"],
    }),
    ("rodilla", "Rodilla", True, {
        T: ["Rotuliano", "Cuadricipital", "Pata de ganso", "Cintilla iliotibial"],
        A: ["Ligamento cruzado anterior", "Ligamento cruzado posterior", "Ligamento lateral interno",
            "Ligamento lateral externo", "Menisco interno", "Menisco externo", "Cartílago",
            "Femoropatelar (dolor delante de la rodilla)"],
        H: ["Rótula", "Tuberosidad tibial (Osgood-Schlatter)", "Punta de la rótula (Sinding-Larsen)"],
        O: ["Bursitis", "Plica"],
    }),
    ("pierna", "Pierna (gemelo y tibia)", True, {
        M: ["Gemelo interno", "Gemelo externo", "Sóleo", "Tibial anterior", "Peroneos"],
        T: ["Tibial posterior"],
        H: ["Tibia (periostitis o sobrecarga)", "Tibia (fractura por estrés)", "Peroné"],
        O: ["Síndrome compartimental"],
    }),
    ("tobillo", "Tobillo", True, {
        T: ["Aquiles", "Peroneos", "Tibial posterior"],
        A: ["Ligamento lateral externo (esguince típico)", "Ligamento deltoideo (parte de dentro)",
            "Sindesmosis (esguince alto)", "Cartílago del astrágalo", "Choque anterior o posterior"],
        H: ["Maléolo externo", "Maléolo interno", "Astrágalo"],
    }),
    ("pie", "Pie", True, {
        T: ["Fascia plantar", "Tibial posterior (inserción)", "Extensores del pie"],
        A: ["Dedo gordo", "Otros dedos", "Mediopié (Lisfranc)"],
        H: ["Metatarsianos (fractura por estrés)", "Escafoides tarsiano",
            "Calcáneo (Sever, zona de crecimiento)", "Sesamoideos"],
        O: ["Ampollas y uñas", "Neuroma de Morton"],
    }),
    ("general", "General u otra zona", False, {
        O: ["Fatiga o sobrecarga general", "Piel", "Otra"],
    }),
]

# Qué le pasa (opcional), según el tejido.
TIPOS = {
    M: ["Contractura o sobrecarga", "Distensión (grado I)", "Rotura fibrilar (grado II)",
        "Rotura (grado III)", "Contusión"],
    T: ["Tendinopatía", "Rotura parcial", "Rotura completa", "Tenosinovitis", "Luxación del tendón"],
    A: ["Esguince leve", "Esguince moderado", "Esguince grave o rotura", "Luxación o subluxación",
        "Lesión de menisco o cartílago", "Inflamación (sinovitis)", "Choque o pinzamiento"],
    H: ["Fractura", "Fractura por estrés", "Edema o sobrecarga ósea", "Zona de crecimiento (apofisitis)",
        "Contusión ósea"],
    O: ["Herida o ampolla", "Irritación de un nervio", "Bursitis", "Hernia", "Golpe o contusión"],
}

# (código, nombre, descripción, peso en la nota global,
#  [(código, texto, peso 1-3, por lado)]) — EJEMPLO: los pesos son inventados.
MOVILIDAD = [
    ("sentadilla", "Sentadilla con brazos arriba",
     "De pie, pies a la anchura de los hombros y brazos estirados por encima de la cabeza; baja todo lo que pueda.",
     1, [
         ("no_paralelo", "No baja del paralelo", 3, False),
         ("valgo", "La rodilla se va hacia dentro (valgo)", 3, True),
         ("talones", "Se levantan los talones", 2, True),
         ("tronco", "El tronco se inclina hacia delante", 2, False),
         ("peso_lado", "Carga más el peso en un lado", 2, False),
         ("brazos", "Los brazos caen hacia delante", 1, False),
         ("dolor", "Dolor al hacerlo", 3, False),
     ]),
    ("zancada", "Zancada en línea",
     "Un pie delante del otro en línea, baja hasta que la rodilla de atrás casi toca el suelo. Se hace con cada pierna delante.",
     1, [
         ("equilibrio", "Pierde el equilibrio", 3, True),
         ("valgo", "La rodilla de delante se va hacia dentro", 3, True),
         ("tronco", "El tronco no se mantiene recto", 2, True),
         ("pelvis", "La pelvis rota o cae", 2, True),
         ("dolor", "Dolor al hacerlo", 3, True),
     ]),
    ("hombro", "Movilidad de hombro (manos a la espalda)",
     "Una mano por encima del hombro y la otra por debajo, intentando juntarlas en la espalda. Se hace con cada brazo arriba.",
     1, [
         ("distancia", "Las manos quedan a más de un palmo", 3, True),
         ("escapula", "Despega la escápula (aleteo)", 2, True),
         ("espalda", "Compensa arqueando la espalda", 1, False),
         ("dolor", "Dolor al hacerlo", 3, True),
     ]),
    ("pierna_recta", "Elevación de pierna recta",
     "Tumbado boca arriba, sube una pierna estirada todo lo que pueda sin doblar la rodilla. Con cada pierna.",
     1, [
         ("altura", "No pasa de la mitad del muslo contrario", 3, True),
         ("rodilla", "Dobla la rodilla de la pierna que sube", 2, True),
         ("otra_pierna", "Se levanta la pierna que está en el suelo", 2, True),
         ("dolor", "Dolor al hacerlo", 3, True),
     ]),
    ("paso_valla", "Paso de valla",
     "Pasa una pierna por encima de una goma a la altura de la tibia y vuelve, sin perder la postura. Con cada pierna.",
     1, [
         ("equilibrio", "Pierde el equilibrio", 3, True),
         ("toca", "Toca la goma", 2, True),
         ("alineacion", "Cadera, rodilla y tobillo no quedan alineados", 2, True),
         ("tronco", "El tronco se mueve", 1, True),
         ("dolor", "Dolor al hacerlo", 3, True),
     ]),
]

# Las de la hoja «Copia test» de Josep (versión del 18/12/2026, con su reparto
# en tres días y las pruebas que solo salen en él: press banca, lanzamiento y
# agarre): (código, nombre, bloque, unidad,
# por lado, mejor, tipo, ajustes, ayuda).
PRUEBAS = [
    # Día 2: fuerza pesada (1 a 5). Día 1: 6, 7, 8 y gemelo.
    ("peso_muerto_hexagonal", "Peso muerto con barra hexagonal", "FUERZA", "kg", False, "MAS", "VALOR", {}, ""),
    ("sentadilla_bulgara", "Sentadilla búlgara", "FUERZA", "kg", False, "MAS", "VALOR", {}, ""),
    ("hip_thrust", "Hip thrust", "FUERZA", "kg", False, "MAS", "VALOR", {}, ""),
    ("press_banca", "Press banca", "FUERZA", "kg", False, "MAS", "VALOR", {}, ""),
    ("dominadas", "Dominadas", "FUERZA", "kg", False, "MAS", "VALOR", {}, "Peso total: el del cuerpo más el lastre"),
    ("lanzamiento_rotacional", "Lanzamiento rotacional con balón medicinal", "FUERZA", "m", True, "MAS",
     "VALOR", {}, "Distancia hacia cada lado"),
    ("agarre", "Fuerza de agarre", "FUERZA", "kg", True, "MAS", "VALOR", {}, "Con cada mano"),
    ("rotacion_externa_hombro", "Rotación externa isométrica de hombro", "FUERZA", "kg", True, "MAS",
     "VALOR", {}, ""),
    ("gemelo_una_pierna", "Elevación de gemelo a una pierna", "FUERZA", "rep.", True, "MAS", "VALOR", {},
     "Repeticiones con cada pierna"),
    # Día 1: saltos y agilidad.
    ("cmj", "CMJ", "SALTO", "cm", False, "MAS", "VALOR", {}, "Salto con contramovimiento"),
    ("sj", "SJ", "SALTO", "cm", False, "MAS", "VALOR", {}, "Salto desde parado (squat jump)"),
    ("dj", "DJ", "SALTO", "", False, "MAS", "VALOR", {}, "Drop jump: el número que da la app de saltos"),
    ("asimetria", "Test de asimetría", "SALTO", "%", False, "MENOS", "VALOR", {}, "Diferencia entre piernas"),
    ("salto_horizontal", "Salto horizontal", "SALTO", "cm", False, "MAS", "VALOR", {}, ""),
    ("t_test", "T test", "AGILIDAD", "s", False, "MENOS", "VALOR", {}, "Tiempo en segundos"),
    # Día 3: carrera.
    ("vam", "VAM (carrera incremental)", "RESISTENCIA", "km/h", False, "MAS", "VAM",
     {"inicio": 10, "incremento": 1, "etapa_s": 60}, "Sale a 10 km/h y sube 1 km/h cada minuto"),
    # Día 1, antes de entrenar.
    ("peso", "Peso", "COMPOSICION", "kg", False, "", "VALOR", {}, "Antes de entrenar"),
    ("altura", "Altura", "COMPOSICION", "cm", False, "", "VALOR", {}, ""),
    ("grasa", "Grasa corporal", "COMPOSICION", "%", False, "", "VALOR", {}, "Antes de entrenar"),
    ("masa_muscular", "Masa muscular", "COMPOSICION", "kg", False, "", "VALOR", {}, ""),
]
