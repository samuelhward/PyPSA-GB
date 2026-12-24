"""The fusion plant and how it would have done on real prices. Pure functions, no I/O."""
from pydantic import BaseModel, ConfigDict, Field

HOURS_PER_PERIOD = 0.5


class Plant(BaseModel):
    """Plant assumptions. The defaults match the PyPSA-GB ``fusion`` study."""

    model_config = ConfigDict(frozen=True)

    name: str = "tokamak-400"
    capacity_mw: float = Field(400, gt=0)
    availability: float = Field(1.0, ge=0, le=1)
    marginal_cost: float = 12.0  # GBP/MWh
    balancing_margin: float = Field(0.1, ge=0)  # bids 10% below cost and offers 10% above, as in PyPSA-GB

    @property
    def bid_price(self) -> float:
        """What the plant pays the operator per MWh it is turned down (it saves its running cost)."""
        return self.marginal_cost * (1 - self.balancing_margin)

    @property
    def offer_price(self) -> float:
        """What the plant is paid per MWh it is turned up."""
        return self.marginal_cost * (1 + self.balancing_margin)


class PeriodResult(BaseModel):
    period: int
    sold_mwh: float  # sold in the wholesale market
    turned_down_mwh: float
    turned_up_mwh: float
    generated_mwh: float
    revenue_gbp: float
    running_cost_gbp: float
    profit_gbp: float  # before capital and fixed costs


class DayResult(BaseModel):
    generated_mwh: float
    capacity_factor: float
    revenue_gbp: float
    running_cost_gbp: float
    profit_gbp: float
    turned_down_mwh: float
    turned_up_mwh: float
    price_captured: float | None  # wholesale GBP/MWh averaged over what it sold
    price_average: float  # plain average over the day
    periods_sold: int
    periods: int


def simulate_period(period: int, market_price: float, system_price: float, imbalance_mwh: float,
                    plant: Plant) -> PeriodResult:
    """One half-hour.

    The plant sells its full output when the market price covers its running cost. The balancing step then
    asks whether it would have been the cheaper action than the one that set the system price: turned down
    when the system was long and the system price was below its bid, turned up when it was idle, the system
    was short and the system price was above its offer. Either way it moves no more energy than the system's
    net imbalance (``imbalance_mwh``: positive when short, negative when long).
    """
    full = plant.capacity_mw * plant.availability * HOURS_PER_PERIOD
    sold = full if market_price >= plant.marginal_cost else 0.0
    down = min(sold, -imbalance_mwh) if imbalance_mwh < 0 and system_price < plant.bid_price else 0.0
    up = min(full - sold, imbalance_mwh) if imbalance_mwh > 0 and system_price > plant.offer_price else 0.0
    generated = sold - down + up
    revenue = sold * market_price - down * plant.bid_price + up * plant.offer_price
    cost = generated * plant.marginal_cost
    return PeriodResult(period=period, sold_mwh=sold, turned_down_mwh=down, turned_up_mwh=up,
                        generated_mwh=generated, revenue_gbp=revenue, running_cost_gbp=cost,
                        profit_gbp=revenue - cost)


def summarise(results: list[PeriodResult], market_prices: list[float], plant: Plant) -> DayResult:
    """Totals for the day; ``market_prices`` is in the same order as ``results``."""
    def total(field: str) -> float:
        return sum(getattr(r, field) for r in results)

    sold = total("sold_mwh")
    wholesale = sum(r.sold_mwh * p for r, p in zip(results, market_prices, strict=True))
    return DayResult(
        generated_mwh=total("generated_mwh"),
        capacity_factor=total("generated_mwh") / (plant.capacity_mw * HOURS_PER_PERIOD * len(results)),
        revenue_gbp=total("revenue_gbp"), running_cost_gbp=total("running_cost_gbp"),
        profit_gbp=total("profit_gbp"), turned_down_mwh=total("turned_down_mwh"),
        turned_up_mwh=total("turned_up_mwh"), price_captured=wholesale / sold if sold else None,
        price_average=sum(market_prices) / len(market_prices),
        periods_sold=sum(r.sold_mwh > 0 for r in results), periods=len(results))
