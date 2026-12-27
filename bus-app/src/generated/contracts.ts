// GENERATED from src/harness/console/contracts.py by scripts/gen-types.mjs — do not edit.

export interface Contracts {
BarsReport?: BarsReport
CampaignReport?: CampaignReport
CorrelationReport?: CorrelationReport
DayGL?: DayGL
DestinationDossier?: DestinationDossier
DestinationIndex?: DestinationIndex
FareMatrix?: FareMatrix
GateItem?: GateItem
GatesBoard?: GatesBoard
GlobalQuote?: GlobalQuote
HoldingsView?: HoldingsView
HouseView?: HouseView
MarketOverview?: MarketOverview
OpeningsBoard?: OpeningsBoard
OptionBank?: OptionBank
PayView?: PayView
PlanningCalendar?: PlanningCalendar
PocketSnapshot?: PocketSnapshot
RolesReport?: RolesReport
TripBanks?: TripBanks
TripConditionsReport?: TripConditionsReport
VisitBank?: VisitBank
VisitSchedule?: VisitSchedule
}
/**
 * `hn finance bars --json`: daily bars + the clustered levels — the price chart's input.
 */
export interface BarsReport {
as_of: (string | null)
bars: Bar[]
days: number
last_close: (number | null)
levels: SupportLevel[]
notes: string[]
sessions: number
symbol: string
}
/**
 * A single OHLCV bar — the chart-able unit.
 */
export interface Bar {
c: number
h: number
l: number
o: number
t: string
v: number
}
/**
 * A clustered swing-low level (see `harness.finance.levels`) — an observation of past
 * price behavior, never a prediction.
 */
export interface SupportLevel {
distance_pct: number
kind: string
last_touch: string
level: number
touches: number
}
export interface CampaignReport {
as_of: string
calendar: Milestone[]
calendar_notes: string[]
in_flight: InFlight[]
mail: {
[k: string]: unknown
}[]
mail_note: string
stale_days: number
}
export interface Milestone {
approx: boolean
date: string
days: number
kind: string
label: string
ref: string
time: string
}
export interface InFlight {
channel: string
comp_signal: string
company: string
days_since: (number | null)
drift: boolean
last_touch: string
location: string
next_date: (string | null)
next_step: string
next_time: string
ref: string
role: string
screen_line: string
stage: string
stale: boolean
url: string
}
/**
 * Daily-return correlation across holdings — the 'is this name a real diversifier?' hard-data
 * surface. Deterministic FACTS (Pearson correlations / beta / dispersion); the interpretation is the
 * agent's narrative, never computed here (the market.build_overview doctrine).
 */
export interface CorrelationReport {
days: number
divergence_days: (DivergenceDay[] | null)
end: string
factor: (string[] | null)
factor_beta: ({
[k: string]: number
} | null)
factor_corr: ({
[k: string]: number
} | null)
matrix: number[][]
n_obs: number
notes: string[]
start: string
symbols: string[]
vol_annual: {
[k: string]: number
}
}
/**
 * A day the focal name's return diverged most from the factor basket — the 'what moved on its
 * own' evidence. Sign-coded gap (focal − factor): positive = focal up while the factor lagged.
 */
export interface DivergenceDay {
date: string
factor_ret_pct: number
focal: string
focal_ret_pct: number
gap_pct: number
members: {
[k: string]: number
}
}
/**
 * Full-book intraday day-G/L estimate: live quotes exact + fund NAV estimated via the proxy +
 * statics flat by definition. An at-a-glance observation surface — the est sleeve reconciles at
 * the EOD NAV sync; statics stay honest via manual balance updates from broker
 * statements. Never a recommendation.
 */
export interface DayGL {
accounts: {
[k: string]: number
}
est_coverage_pct: (number | null)
est_day_gl: (number | null)
exact_day_gl: number
flat_value: number
fund_basis: (string | null)
fund_day_gl: (number | null)
fund_title: string
groups: DayGLGroup[]
net_worth: number
notes: string[]
positions: DayGLPosition[]
quote_gaps: string[]
quoted_positions: number
rows: DayGLRow[]
total_day_gl: (number | null)
total_day_pct: (number | null)
}
/**
 * The day's dollars summed over a named set of positions.
 */
export interface DayGLGroup {
count: number
day_gl: number
id: string
label: string
value: number
}
/**
 * One priced position's part of the day: the row behind a ranked day-move bar.
 */
export interface DayGLPosition {
account: string
basis: string
day_gl: number
day_pct: (number | null)
group: string
kind: string
market_value: number
name: string
symbol: string
total_gl_pct: (number | null)
}
/**
 * One sleeve of the full-book day-G/L decomposition.
 */
export interface DayGLRow {
basis: string
day_gl: (number | null)
day_pct: (number | null)
detail: string
kind: string
label: string
value: number
}
/**
 * `hn travel destination SLUG --json`.
 */
export interface DestinationDossier {
access: string
airport: string
archetype: string
best_months: number[]
blurb: string
cheapest: (CheapestFare | null)
counts: DestinationCounts
doc: string
fares: FareWindow[]
food: FoodBank[]
hero: (string | null)
hero_caption: string
home_airport: string
home_direct: boolean
in_season: (boolean | null)
lodging: LodgingWindow[]
lodging_anchors: string[]
name: string
region: string
screens: string[]
season_note: string
seasonal: SeasonalRow[]
slug: string
tags: string[]
trip_shape: string
}
export interface CheapestFare {
age_days: (number | null)
depart: string
home: boolean
nonstop: boolean
origin: string
price: number
researched: (string | null)
}
export interface DestinationCounts {
flights: number
food: number
lodging: number
}
export interface FareWindow {
age_days: (number | null)
depart: string
dest_iata: (string | null)
origins: OriginFares[]
past: boolean
report: string
researched: (string | null)
return: (string | null)
}
export interface OriginFares {
aircraft: string
airline: string
duration_min: (number | null)
economy: (number | null)
economy_nonstop: (number | null)
first: (number | null)
home: boolean
origin: string
}
export interface FoodBank {
report: string
researched: string
rows: FoodRow[]
}
export interface FoodRow {
area: (string | null)
label: (string | null)
note: string
place: string
rating: (string | null)
}
export interface LodgingWindow {
age_days: (number | null)
check_in: string
check_out: (string | null)
hotels: LodgingProperty[]
nights: (number | null)
past: boolean
report: string
researched: (string | null)
}
export interface LodgingProperty {
band: (string | null)
deal: string
hotel_class: (number | null)
link: string
name: string
photo: (string | null)
price_per_night: (number | null)
rating: (number | null)
reviews: (number | null)
total: (number | null)
}
export interface SeasonalRow {
cost: string
end: string
name: string
note: string
place: string
start: string
times: string
url: string
verified: string
verify: string
}
/**
 * `hn travel destinations --json`.
 */
export interface DestinationIndex {
archetypes: string[]
default: (string | null)
entries: DestinationEntry[]
home_airport: string
regions: string[]
scope: string
}
/**
 * One destination in the picker.
 */
export interface DestinationEntry {
airport: string
archetype: string
best_months: number[]
blurb: string
cheapest: (CheapestFare | null)
counts: DestinationCounts
doc: string
hero: (string | null)
home_airport: string
home_direct: boolean
in_season: (boolean | null)
name: string
region: string
slug: string
}
/**
 * `hn travel fares --json`.
 */
export interface FareMatrix {
home_airport: string
rows: FareRoute[]
today: string
windows: FareWindowHead[]
}
export interface FareRoute {
cells: {
[k: string]: FareCell
}
dest_iata: string
home: boolean
low: number
names: string[]
origin: string
slugs: string[]
}
export interface FareCell {
age_days: (number | null)
first: (number | null)
nonstop: boolean
price: number
report: string
researched: (string | null)
with_stops: (number | null)
}
export interface FareWindowHead {
depart: string
key: string
label: string
return: (string | null)
}
/**
 * One upcoming binary on the plan's calendar — a held-name print, a macro event, or an RSU
 * vest of the concentrated holding (a vest re-arms the wash window + fires the
 * sell-at-vest pattern, so it ranks on the same countdown).
 *
 * The structured twin of what pulse's print_soon/macro_soon flags carry as prose: the
 * gates board renders these as countdown bars, so every
 * field a bar needs is first-class here instead of parsed out of a message string.
 */
export interface GateItem {
confirmed: boolean
date: (string | null)
days: (number | null)
kind: string
label: string
symbol: (string | null)
}
/**
 * The plan-gates contract — upcoming prints + macro events inside the horizon, sorted
 * imminent-first. `gates` is the viz sniff signature (disjoint from every other shape).
 */
export interface GatesBoard {
as_of: string
gates: GateItem[]
horizon_days: number
notes: string[]
}
/**
 * One rail card: last price + day change vs previous close, with venue state/time.
 *
 * Futures rows also name the DATED contract they quote (see futures_calendar): `symbol` stays
 * the rail's continuous key (`BZ=F` — scalars and dashboards key on it), `contract` is what was
 * actually fetched (`BZX26.NYM`), `contract_month` is the printed month ('Nov 26'), and on a roll
 * day `rolled_from` names the month the rule left. `contract_month` None on a future = the dated
 * symbol was unavailable and the row fell back to Yahoo's continuous alias — the notes say so.
 */
export interface GlobalQuote {
change: (number | null)
change_pct: (number | null)
contract: (string | null)
contract_month: (string | null)
live: boolean
market_state: string
market_time: (number | null)
name: string
price: (number | null)
roll_day: boolean
rolled_from: (string | null)
session_date: (string | null)
session_label: string
session_note: string
source: string
symbol: string
}
/**
 * `hn finance holdings-view --json`.
 */
export interface HoldingsView {
account: string
account_value: number
added_note: string
cash: number
checks: CheckView[]
day_pct: (number | null)
day_usd: (number | null)
decisions_as_of: (string | null)
fall: Fall
lanes: LaneTotal[]
moves: MoveView[]
notes: string[]
positions: HeldPosition[]
price_basis: string
risk_error: string
risk_from: string
risk_to: string
since: (string | null)
today: string
warnings: string[]
}
export interface CheckView {
confirmed: boolean
date: string
label: string
symbols: string[]
}
/**
 * What the account's beta says about one large market fall: a straight line, not a forecast.
 */
export interface Fall {
account_pct: (number | null)
limit_pct: (number | null)
market: string
market_pct: number
}
export interface LaneTotal {
count: number
id: ("build" | "hold" | "decide" | "leaving")
label: string
pct: number
value: number
}
export interface MoveView {
buys: string[]
ref: (string | null)
sells: string[]
state: string
usd: number
}
export interface HeldPosition {
added: (number | null)
appraisal: (Appraisal | null)
appraisal_missing: string
avg_cost: (number | null)
beta: (number | null)
day_estimated: boolean
day_pct: (number | null)
discussed: boolean
gain_pct: (number | null)
job: string
lane: ("build" | "hold" | "decide" | "leaving")
money_pct: number
name: string
quote: (string | null)
quote_date: (string | null)
revisit_if: (string | null)
revisit_words: (string | null)
risk_pct: (number | null)
shares: number
source: (string | null)
stand_in: string
symbol: string
value: number
what_changed: (string | null)
}
/**
 * The entry appraisal against the projections bank, shown behind a click.
 */
export interface Appraisal {
as_of: string
entry_edge: number
entry_item_level: number
item_level: number
provenance: string
rarity: string
}
export interface HouseView {
as_of: string
available: boolean
controls: (Controls | null)
hint: string
listings: ListingRow[]
listings_status: Status
loop: [unknown, unknown][]
loop_note: string
market: Reading[]
metro: string
money: (Money | null)
money_status: Status1
payments: Payment[]
rate: (number | null)
rate_date: string
rate_status: Status2
reason: string
sale_columns: string[]
sales: unknown[][]
sales_counties: string[]
sales_since: string
sales_status: Status3
values_month: string
values_status: Status4
zips: Zip[]
}
export interface Controls {
closing_pct: number
conforming_limit: (number | null)
down_pct: number
insurance_month: number
min_lot: number
min_sqft: number
price: number
price_high: number
price_low: number
tax_pct: number
upkeep_pct: number
}
export interface ListingRow {
address: string
baths: number
beds: number
city: string
features: string[]
first_seen: string
has_sales: boolean
hoa_month: (number | null)
last_seen: string
link: string
lot: (number | null)
open_day: (string | null)
open_house: (string | null)
photo: (string | null)
price: number
prices: [unknown, unknown][]
similar: number
similar_median: (number | null)
sqft: number
status: string
was: (number | null)
zip: string
}
export interface Status {
error: string
fetched: string
ok: boolean
}
export interface Reading {
format: string
from_zero: boolean
key: string
label: string
months: [unknown, unknown][]
}
export interface Money {
ahead: MonthAhead[]
free: number
invested: number
living_month: number
paycheck_month: number
price_basis: string
rent_month: number
reserves: [unknown, unknown][]
unrealized_gain: (number | null)
usable: number
}
export interface MonthAhead {
added: number
month: string
}
export interface Status1 {
error: string
fetched: string
ok: boolean
}
/**
 * The loan payment on the area's typical home in one month, 20% down at that month's rate.
 */
export interface Payment {
month: string
payment: number
rate: number
value: number
}
export interface Status2 {
error: string
fetched: string
ok: boolean
}
export interface Status3 {
error: string
fetched: string
ok: boolean
}
export interface Status4 {
error: string
fetched: string
ok: boolean
}
export interface Zip {
city: string
county: string
geometry: {
[k: string]: unknown
}
has_sales: boolean
value: number
year_change: (number | null)
zip: string
}
/**
 * Bird's-eye, point-in-time market read: indices + breadth + sector rotation + semis + mega-cap
 * dispersion. A pure deterministic gather (one Alpaca snapshots call) + computed facts — the
 * interpretive 'take' is a separate agent artifact (finance/market/take.md), so the dashboard never
 * depends on a live model call.
 */
export interface MarketOverview {
as_of: (string | null)
breadth: MarketBreadth
credit: MarketQuote[]
indices: MarketQuote[]
laggards: MarketMover[]
leaders: MarketMover[]
megacap: MarketQuote[]
notes: string[]
pairs: MarketPair[]
price_basis: string
rates: MarketQuote[]
sectors: MarketQuote[]
semis: MarketQuote[]
}
/**
 * Deterministic breadth FACTS — never a risk-on/off verdict (that judgment is the agent's
 * narrative, written into finance/market/take.md). `equal_weight_minus_cap_pct` (RSP − SPY) is the
 * headline tell: positive = the average stock beats the mega-cap-weighted index (broadening);
 * negative = a narrow, mega-cap-led tape.
 */
export interface MarketBreadth {
credit_hy_minus_tsy_pct: (number | null)
equal_weight_minus_cap_pct: (number | null)
hyg_pct: (number | null)
kre_pct: (number | null)
megacap_avg_pct: (number | null)
megacap_spread_pct: (number | null)
rsp_pct: (number | null)
sectors_advancing: number
sectors_declining: number
semis_avg_pct: (number | null)
spy_pct: (number | null)
tip_minus_ief_pct: (number | null)
tsy_long_minus_short_pct: (number | null)
}
/**
 * One instrument in the bird's-eye market basket — a Quote flattened with its display label and
 * group (indices | sectors | semis | megacap). `day_change`/`day_change_pct` are materialized (not
 * computed properties) so the dashboard plucks them directly from the JSON.
 */
export interface MarketQuote {
available: boolean
day_change: (number | null)
day_change_pct: (number | null)
group: string
label: string
note: string
prev_close: (number | null)
price: (number | null)
symbol: string
trend: (MarketTrend | null)
}
/**
 * Where an instrument sits against its own recent past: its last daily closes (oldest first) and
 * its distance from the highest close of the lookback. Close-based throughout, so the line, the
 * high and the distance are the same kind of number.
 */
export interface MarketTrend {
closes: number[]
from_high_pct: (number | null)
high: (number | null)
high_date: (string | null)
lookback_sessions: number
}
/**
 * A leader/laggard entry — the biggest movers across sectors/semis/mega-caps.
 */
export interface MarketMover {
day_change_pct: (number | null)
group: string
label: string
symbol: string
}
/**
 * Two legs of the tape set side by side, with the gap between them stated in words: the facts
 * behind "what kind of day was it" (who led, by how much), never a verdict on what it means.
 * `gap_pct` is leg A minus leg B in percentage points; `sentence` names the leader and follows
 * the sign, so a reader of the JSON and a widget drawing it say the same thing.
 */
export interface MarketPair {
a_label: string
a_pct: (number | null)
b_label: string
b_pct: (number | null)
gap_pct: (number | null)
key: string
sentence: string
title: string
}
export interface OpeningsBoard {
as_of: string
attribution: string
companies: BoardCompany[]
groups: BoardGroup[]
home: string
left_out: number
pick: (string | null)
previous: string
unread: string[]
}
export interface BoardCompany {
capped: boolean
closed: (number | null)
company: string
doc: (string | null)
kept_from: (string | null)
openings: BoardOpening[]
pay: (BoardPay | null)
screen_flag: string
slug: string
}
export interface BoardOpening {
days_old: (number | null)
group: string
new: boolean
place: string
place_class: string
posted: string
staff_up: boolean
title: string
url: string
}
export interface BoardPay {
cash: number
confirmed: boolean
level: string
liquid: number
listed: boolean
stock: number
}
export interface BoardGroup {
key: string
label: string
one: string
}
export interface OptionBank {
doc: string
end: (string | null)
lanes: OptionLane[]
nights: (number | null)
note: string
options: OptionCard[]
problems: string[]
researched: (string | null)
start: (string | null)
tags: OptionTag[]
travelers: number
trip: string
trip_name: string
}
export interface OptionLane {
count: number
id: string
label: string
}
export interface OptionCard {
all_in: (number | null)
all_in_basis: (string | null)
destination: (string | null)
destination_doc: (string | null)
drive: boolean
fare: (OptionFare | null)
food: (string | null)
hero: (string | null)
id: string
in_band: (OptionStay | null)
lane: (string | null)
lane_label: (string | null)
lodging: (OptionLodging | null)
name: string
note: string
rank: number
shortlist: boolean
splurge: (OptionStay | null)
star: boolean
stays: OptionStay[]
tags: string[]
why: string
}
export interface OptionFare {
age_days: (number | null)
nonstop: boolean
origin: string
price: number
report: (string | null)
researched: (string | null)
source: string
}
export interface OptionStay {
age_days: (number | null)
image: (string | null)
link: (string | null)
name: string
nightly: (number | null)
rating: (number | null)
researched: (string | null)
reviews: (number | null)
stars: (number | null)
tier: (string | null)
}
/**
 * The nightly range a lodging report gives when the file lists no stays for the option.
 */
export interface OptionLodging {
age_days: (number | null)
basis: number
basis_name: string
high: number
low: number
report: string
researched: (string | null)
}
export interface OptionTag {
count: number
tag: string
}
export interface PayView {
anchor: (number | null)
attribution: string
companies: PayCompany[]
default_seat: string
no_level_data: string[]
places: PayOption[]
seats: PayOption[]
target: (number | null)
totals_only: PayTotal[]
}
export interface PayCompany {
company: string
doc: (string | null)
fetched: string
on_watchlist: boolean
parent: string
places: {
[k: string]: PayLevel[]
}
seats: {
[k: string]: PaySeat
}
slug: string
ticker: string
url: string
}
export interface PayLevel {
base: number
bonus: number
level: string
liquid: number
median: number
p10: (number | null)
p90: (number | null)
stock: number
title: (string | null)
total: number
}
export interface PaySeat {
confirmed: boolean
level: string
}
export interface PayOption {
key: string
label: string
}
/**
 * A company with a median on file but no split between cash and stock.
 */
export interface PayTotal {
company: string
fetched: string
median: number
}
/**
 * `hn travel upcoming --json`: the Planning tab's top band. `upcoming` = live and dated,
 * soonest first; `someday` = live-but-undated plus parked ideas — listed, never counted down.
 */
export interface PlanningCalendar {
as_of: string
someday: CalendarCard[]
upcoming: CalendarCard[]
}
/**
 * One Planning "on the calendar" card: a live (or parked) trip or visit at a glance.
 */
export interface CalendarCard {
anchor: string
cover: (string | null)
days: (number | null)
decision: boolean
destination: string
doc: string
end: (string | null)
kind: string
name: string
slug: string
start: (string | null)
status: string
title: string
when: string
who: string[]
window: string
}
export interface PocketSnapshot {
entries: PocketEntry[]
live: string
online: boolean
queued: PocketQueued[]
status: PocketStatus
}
export interface PocketEntry {
id: (string | null)
ok: (boolean | null)
role: string
seq: number
text: string
tool: (string | null)
truncated: (boolean | null)
ts: string
}
export interface PocketQueued {
id: string
text: string
ts: string
}
export interface PocketStatus {
actor: (string | null)
branch: (string | null)
claude_version: (string | null)
context_max: (number | null)
context_used: (number | null)
conversation_id: (string | null)
cost_usd: (number | null)
cwd: (string | null)
duration_ms: (number | null)
effort: (string | null)
harness_version: (string | null)
limit_status: (string | null)
limits: {
[k: string]: PocketLimit
}
mcp: {
[k: string]: string
}
mode: (string | null)
model: (string | null)
seal: PocketSeal
session_id: (string | null)
started_at: (string | null)
state: (string | null)
turn_cost_usd: (number | null)
turn_started_at: (string | null)
turns: (number | null)
updated_at: (string | null)
}
export interface PocketLimit {
resets_at: (number | null)
utilization: (number | null)
}
export interface PocketSeal {
checked_at: (string | null)
failures: string[]
ok: boolean
}
/**
 * `hn career roles --json` — the Openings tab.
 */
export interface RolesReport {
anchor: number
as_of: string
bands: {
[k: string]: number
}
companies: RoleCompany[]
constitution: string
counts: RoleCounts
filters: RoleFilters
rows: RoleItem[]
screen_gated: RoleItem[]
}
export interface RoleCompany {
company: string
new: number
on_profile: number
openings: number
slug: string
}
export interface RoleCounts {
fit: {
[k: string]: number
}
new: number
shown: number
total: number
}
export interface RoleFilters {
company: string
location: string
new: boolean
}
export interface RoleItem {
base_ilvl: (number | null)
base_source: string
comp: (CompEstimate | null)
company: string
company_ilvl: (number | null)
company_median_tc: (number | null)
company_mods: number
company_rarity: (string | null)
days_old: (number | null)
doc: (string | null)
final_ilvl: (number | null)
first_seen: string
fit: string
lane: string
level: string
location: string
location_class: string
modifier_sum: number
modifiers: Modifier[]
new: boolean
profile: (string | null)
rarity: string
salary: string
screen_flag: string
screened_out: boolean
shape: string
slug: string
title: string
updated: string
url: string
}
/**
 * The role's likely level on its company's levels.fyi ladder and that rung's median TC, with the
 * neighboring rungs' medians as the low/high edges (levels.fyi publishes medians per level, not
 * percentiles). `basis` says how the rung was chosen; `note` names any fallback.
 */
export interface CompEstimate {
attribution: string
band: string
basis: string
high_level: (string | null)
high_tc: (number | null)
ilvl: (number | null)
level: string
location: string
low_level: (string | null)
low_tc: (number | null)
median_tc: number
note: string
}
export interface Modifier {
family: string
how: string
key: string
name: string
source: string
value: number
}
/**
 * `hn travel banks --json`: the Visits/Trips picker.
 */
export interface TripBanks {
default: (string | null)
entries: TripEntry[]
scope: string
}
/**
 * One picker tile: a visit or trip folder and what it carries.
 */
export interface TripEntry {
cover: (string | null)
date: string
destination: string
doc: string
end: (string | null)
kind: string
live: boolean
options: number
outings: number
phase: ("live" | "someday" | "past")
photos: number
restaurants: number
scheduled: number
slug: string
start: (string | null)
status: string
title: string
when: string
}
export interface TripConditionsReport {
horizon_days: number
today: string
trips: TripConditions[]
}
export interface TripConditions {
doc: string
end: string
forecast_from: string
kind: string
note: string
places: PlaceConditions[]
slug: string
start: string
starts_in: number
status: string
title: string
}
export interface PlaceConditions {
air: {
[k: string]: unknown
}[]
in_season: (boolean | null)
location: string
name: string
note: string
rows: {
[k: string]: string
}[]
}
/**
 * `hn travel bank --json`: the resolved visit and its merged bank.
 */
export interface VisitBank {
doc: string
end: (string | null)
groups: BankGroup[]
items: BankItem[]
notes: string[]
outings_title: string
restaurants_title: string
start: (string | null)
title: string
visit: string
}
export interface BankGroup {
count: number
key: string
kind: ("outing" | "restaurant")
label: string
}
/**
 * One tile: an outing or a restaurant, normalized to a shared shape.
 */
export interface BankItem {
area: (string | null)
confirm: (string | null)
cuisine: (string | null)
drive_min: (number | null)
extra: {
[k: string]: unknown
}
gallery: boolean
gallery_from: (string | null)
group: string
group_label: string
hours: string[]
id: string
image: (string | null)
images: string[]
indoor: (boolean | null)
kind: ("outing" | "restaurant")
label: string
lane: (string | null)
lat: (number | null)
links: {
[k: string]: string
}
lon: (number | null)
meals: string[]
note: (string | null)
phone: (string | null)
place_id: (string | null)
price: (string | null)
rating: (number | null)
reviews: (number | null)
season: (string | null)
status: (string | null)
why: (string | null)
yelp_rating: (number | null)
}
/**
 * `hn travel schedule --json`: the resolved visit, a column per date, and its bank.
 */
export interface VisitSchedule {
availability_groups: AvailabilityGroup[]
bank: VisitBank
day_end: string
day_start: string
days: ScheduleDay[]
doc: string
end: (string | null)
evening_start: (string | null)
kind: string
marker_cats: MarkerCat[]
marker_label: string
precip_unit: string
start: (string | null)
subtitle: string
temp_unit: string
title: string
visit: string
weather_note: string
weather_place: string
}
export interface AvailabilityGroup {
color: (string | null)
key: string
label: string
}
export interface ScheduleDay {
availability: string[]
date: string
items: ScheduleItem[]
markers: Marker[]
weather: (DayWeather | null)
weekday: string
}
export interface ScheduleItem {
bank_id: (string | null)
bank_match: (("explicit" | "label") | null)
date: string
end: (string | null)
label: string
lane: (string | null)
note: (string | null)
penciled: boolean
start: (string | null)
}
export interface Marker {
cat: (string | null)
date: string
label: string
time: (string | null)
}
export interface DayWeather {
condition: string
high: (number | null)
low: (number | null)
precip_hours: (number | null)
precip_prob: (number | null)
precip_sum: (number | null)
wet: boolean
}
export interface MarkerCat {
color: (string | null)
key: string
label: string
}
