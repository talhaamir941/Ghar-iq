"""AI price estimator: any signed-in user can ask what a property should cost."""
from flask import Blueprint, render_template
from flask_login import login_required

import predictor
from forms import EstimatorForm

bp = Blueprint("estimator", __name__, url_prefix="/estimator")


@bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    form = EstimatorForm()
    ready, problem = predictor.status()
    result = error = None
    if form.validate_on_submit():
        try:
            price = predictor.predict_price(
                property_type=form.property_type.data, size_value=form.size_value.data,
                size_unit=form.size_unit.data, purpose=form.purpose.data, location=form.location.data, built_year=form.built_year.data,
                bedrooms=form.bedrooms.data, bathrooms=form.bathrooms.data, parking=form.parking.data)
            result = {"price": price, "rent": form.purpose.data == "rent"}
        except predictor.EstimatorUnavailable as exc:
            ready, problem = False, str(exc)
        except predictor.NotCovered as exc:
            error = str(exc)
        except Exception:      # a place or type the model has not seen, etc. - never show a stack trace
            from flask import current_app
            current_app.logger.exception("Price estimate failed")
            error = "The model could not price this property. Please check the details and try again."
    return render_template("estimator/index.html", form=form, ready=ready, problem=problem, result=result,
                           error=error, locations=predictor.known_locations()[:5000], cities=predictor.cities()), (400 if form.errors else 200)
