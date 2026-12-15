import os
from pathlib import Path

# starplot (>= 0.17) télécharge ses catalogues (~90 Mo) au premier usage, par défaut
# dans le dossier courant. Ils vont dans back/starplot-data, quel que soit le dossier
# de lancement. À fixer avant le premier import de starplot.
STARPLOT_DATA_PATH = Path(__file__).resolve().parent.parent / "starplot-data"
os.environ.setdefault("STARPLOT_DATA_PATH", str(STARPLOT_DATA_PATH))


from starplot import OpticPlot, DSO, _, MapPlot, Observer, Refractor
from starplot.projections import Mercator
from starplot.callables import color_by_bv
from starplot.styles import PlotStyle, ZOrder, extensions
from datetime import datetime, timezone
import io
import tempfile


def _to_png(plot) -> io.BytesIO:
    """starplot >= 0.17 n'exporte que vers un fichier, au format donné par l'extension."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "plot.png"
        plot.export(str(path))
        return io.BytesIO(path.read_bytes())

def generate_dso_image(object_name: str) -> io.BytesIO:
    if object_name.upper().startswith('M'):
         object_name = object_name[1:]
    dso = DSO.get(m=object_name)
    if not dso:
        dso = DSO.get(name=object_name)
    
    if not dso:
            return None
    
    dt = datetime(2024, 11, 29, 23, 0, 0, tzinfo=timezone.utc)

    style = PlotStyle().extend(
        extensions.GRAYSCALE_DARK,
        extensions.OPTIC,
    )

    plot = OpticPlot(
        ra=dso.ra,
        dec=dso.dec,
        observer=Observer(dt=dt, lat=50.6667, lon=3.15),
        optic=Refractor(
            focal_length=250,
            eyepiece_focal_length=11,
            eyepiece_fov=100,
        ),
        style=style,
        resolution=400,
        autoscale=True,
    )

    plot.stars(where=[_.magnitude < 14], color_fn=color_by_bv, bayer_labels=True)
    plot.dsos(where=[_.magnitude < 4.1], where_labels=False)
    plot.rectangle(
        center=(dso.ra, dso.dec), height_degrees=2, width_degrees=2,
        style={"fill": None, "stroke": "#ed7eed", "stroke_width": 2},
    )
    return _to_png(plot)

def generate_map(object_name:str)-> io.BytesIO:
    style = PlotStyle().extend(
        extensions.BLUE_LIGHT,
        extensions.MAP,
    )
    

    if object_name.upper().startswith('M'):
         object_name = object_name[1:]
    dso = DSO.get(m=object_name)
    if not dso:
        dso = DSO.get(name=object_name)
    
    if not dso:
            return None
    p = MapPlot(
        # Projection centrée sur l'objet : sa coupure (à 180° du centre) reste hors
        # champ, même près de 0h (M31, M52) où ra_min ou ra_max sort de [0, 360].
        projection=Mercator(center_ra=dso.ra),
        ra_min=(dso.ra-30),
        ra_max=(dso.ra+30),
        dec_min=max(dso.dec-20, -90),
        dec_max=min(dso.dec+20, 90),
        style=style,
        resolution=2000,
        autoscale=True,
    )
    p.gridlines()
    p.constellations()
    p.constellation_borders()

    p.stars(where=[_.magnitude < 6], bayer_labels=True, where_labels=[_.magnitude < 5])

    p.open_clusters(
        where=[_.size < 1, _.magnitude < 9],
        where_labels=False,
        label_fn=lambda d: d.ngc,
        where_true_size=False,
    )
    p.open_clusters(
        # plot larger clusters as their true apparent size
        where=[_.size > 1, (_.magnitude < 9) | (_.magnitude.isnull())],
        where_labels=False,
    )

    p.nebula(
        where=[(_.magnitude < 9) | (_.magnitude.isnull())],
        where_labels=False,
        label_fn=lambda d: d.ngc,
    )

    #p.galaxies()
    p.dsos(where=[_.magnitude < 8], where_labels=False)
    
    p.constellation_labels()
    p.milky_way()
    p.ecliptic()

    p.marker(
        ra=dso.ra,
        dec=dso.dec,
        style={
            "marker": {
                "size": 80,
                "symbol": "circle",
                "fill": "#ed7eed",
                "stroke": "#e0c1e0",
                "opacity": 0.8,
                "zorder": ZOrder.LAYER_5,  # au-dessus de l'ellipse des grands objets (M31)
            },
            "label": {
                "font_size": 25,
                "font_weight": 700,
                "fill": "#c83cc8",
                "opacity": 1,
            },
        },
        label="Mel 111",
    )


    return _to_png(p)