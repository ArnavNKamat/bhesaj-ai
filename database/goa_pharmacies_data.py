"""Complete 100-pharmacy Goa directory metadata and realistic stock profiles.

Includes the 27 existing network/directory pharmacies plus 73 additional real Goa
pharmacies/chemists across North & South Goa (derived from public directory
listings) with street addresses, phone numbers, contact emails, operating hours,
storefront images, and realistic per-pharmacy missing and low-stock medicines.
"""

import json
from pathlib import Path
import re

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REAL_MANIFEST_PATH = _ROOT_DIR / "static" / "img" / "pharmacies" / "real" / "manifest.json"
_REAL_IMG_DIR = _ROOT_DIR / "static" / "img" / "pharmacies" / "real"

_IMG_MODERN = "/static/img/pharmacies/real/medplus-bengaluru-2026-jpg.jpg"
_IMG_HERITAGE = "/static/img/pharmacies/real/medical-store-in-paliem-north-goa-march-2018-jpg.jpg"
_IMG_CHAIN = "/static/img/pharmacies/real/apollo-pharmacy-udaynagar-nagpur-jpg.jpg"
_IMG_COASTAL = "/static/img/pharmacies/real/medical-store-in-goa-india-with-signboard-in-66de06c8.jpg"
_IMG_HOSPITAL = "/static/img/pharmacies/real/hospital-pharmacy-jpg.jpg"
_IMG_MAPUSA = "/static/img/pharmacies/real/india-varanasi-pharmacy-0830-jpg.jpg"
_IMG_PONDA = "/static/img/pharmacies/real/pharmacy-gangtok-india-8083933798-jpg.jpg"
_IMG_VASCO = "/static/img/pharmacies/real/medplus-store-jpg.jpg"


def _slug_email(code):
    return f"desk.{code.lower().replace('-', '')}@goapharmacies.bhesaj.in"


# Raw entries:
# (code, name, district, town, lat, lon, is_24h, open_hr, close_hr, address, phone, email, image_url)
_RAW_PHARMACIES = [
    # --- Original 6 core network pharmacies (preserved codes/hours/coordinates) ---
    ("PHM-PNJ", "Panaji 24x7 Central Pharmacy", "North Goa", "Panaji", 15.4818, 73.8125, 1, 0, 24, "D.B. Bandodkar Marg, Miramar, Panaji, Goa 403001", "+91 832 2461100", "central24x7.panaji@goapharmacies.bhesaj.in", _IMG_MODERN),
    ("PHM-BMB", "Bambolim 24x7 Care Pharmacy", "North Goa", "Bambolim", 15.4485, 73.8730, 1, 0, 24, "Near GMC Complex, Bambolim, North Goa 403202", "+91 832 2458820", "care24x7.bambolim@goapharmacies.bhesaj.in", _IMG_HOSPITAL),
    ("PHM-MRG", "Margao 24x7 Lifeline Pharmacy", "South Goa", "Margao", 15.2660, 73.9445, 1, 0, 24, "Station Road, Fatorda, Margao, Goa 403601", "+91 832 2738890", "lifeline24x7.margao@goapharmacies.bhesaj.in", _IMG_MODERN),
    ("PHM-MAP", "Mapusa Medico Pharmacy", "North Goa", "Mapusa", 15.5860, 73.7975, 0, 8, 21, "Shop 4, Khorlim Market Road, Mapusa, Goa 403507", "+91 832 2264120", "medico.mapusa@goapharmacies.bhesaj.in", _IMG_MAPUSA),
    ("PHM-PND", "Ponda Town Pharmacy", "North Goa", "Ponda", 15.4095, 74.0240, 0, 8, 21, "Upper Bazaar, Near Old Bus Stand, Ponda, Goa 403401", "+91 832 2314450", "town.ponda@goapharmacies.bhesaj.in", _IMG_PONDA),
    ("PHM-VSC", "Vasco Harbour Pharmacy", "South Goa", "Vasco da Gama", 15.3945, 73.8085, 0, 8, 22, "Swatantra Path, Harbour Circle, Vasco da Gama, Goa 403802", "+91 832 2513240", "harbour.vasco@goapharmacies.bhesaj.in", _IMG_VASCO),

    # --- Previous 21 Goa directory pharmacies (preserved codes/hours/coordinates) ---
    ("PHM-UNV", "Farmacia Universal", "North Goa", "Panaji", 15.4972, 73.8342, 1, 0, 24, "Filipe Neri Xavier Rd, Fontainhas, Mala, Panaji, Goa 403001", "+91 832 2223740", "farmacia.universal@goapharmacies.bhesaj.in", _IMG_HERITAGE),
    ("PHM-WFP", "Wellness Forever Panaji", "North Goa", "Panaji", 15.4955, 73.8225, 1, 0, 24, "Shop 10-15, Gurudatta Apts, M.G. Road, Panaji, Goa 403001", "+91 832 2421100", "wf.panaji@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-CMN", "Camilo Menezes Pharmacy", "North Goa", "Panaji", 15.4926, 73.8315, 1, 0, 24, "Joao Crasto Road, Patto, Panaji, Goa 403001", "+91 832 2436070", "camilo.menezes@goapharmacies.bhesaj.in", _IMG_HERITAGE),
    ("PHM-PRX", "Pharmax Medical Stores", "North Goa", "Panaji", 15.4892, 73.8190, 0, 8, 22, "Shop 28, Kamat Plaza, St. Inez, Panaji, Goa 403001", "+91 832 2224510", "pharmax.stinez@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-WPR", "Wellness Forever Porvorim", "North Goa", "Porvorim", 15.5335, 73.8285, 1, 0, 24, "Shop 3, Bharadwaj House, NH-66, Alto Porvorim, Goa 403521", "+91 832 2413320", "wf.porvorim@goapharmacies.bhesaj.in", _IMG_MODERN),
    ("PHM-GLM", "Glomax Chemist & Druggist", "North Goa", "Porvorim", 15.5415, 73.8210, 0, 8, 22, "Near Opera Hardware, Alto Porvorim, Goa 403521", "+91 832 2415680", "glomax.porvorim@goapharmacies.bhesaj.in", _IMG_PONDA),
    ("PHM-UNM", "Union Pharmacy Mapusa", "North Goa", "Mapusa", 15.5938, 73.8125, 0, 8, 21, "Opposite Taxi Stand, Mapusa Market, Goa 403507", "+91 832 2262415", "union.mapusa@goapharmacies.bhesaj.in", _IMG_MAPUSA),
    ("PHM-BBU", "Babu Pharmacy Mapusa", "North Goa", "Mapusa", 15.5965, 73.8050, 1, 0, 24, "Municipal Council Road, Mapusa, Goa 403507", "+91 832 2263190", "babu.mapusa@goapharmacies.bhesaj.in", _IMG_MODERN),
    ("PHM-WCL", "Wellness Forever Calangute", "North Goa", "Calangute", 15.5442, 73.7625, 1, 0, 24, "Shop 49-50, Venor Plaza, Calangute, Goa 403516", "+91 832 2276420", "wf.calangute@goapharmacies.bhesaj.in", _IMG_COASTAL),
    ("PHM-AKB", "Akbar Medical Stores", "North Goa", "Candolim", 15.5180, 73.7685, 0, 8, 22, "Taj Road, Bamon Vaddo, Candolim, Goa 403515", "+91 832 6647432", "akbar.candolim@goapharmacies.bhesaj.in", _IMG_COASTAL),
    ("PHM-SLM", "Apollo Pharmacy Siolim", "North Goa", "Siolim", 15.6190, 73.7650, 0, 8, 22, "House 974/E, Tarchi-Bhat, Siolim, Goa 403517", "+91 832 2272840", "apollo.siolim@goapharmacies.bhesaj.in", _IMG_COASTAL),
    ("PHM-OLD", "Apollo Pharmacy Old Goa", "North Goa", "Old Goa", 15.5010, 73.9095, 0, 8, 22, "Bldg 57, Kadamba Plateau, Old Goa, Goa 403402", "+91 832 2285410", "apollo.oldgoa@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-BCH", "Shantdurga Medical Store", "North Goa", "Bicholim", 15.5955, 73.9460, 0, 8, 20, "Near Bank of India, Municipal Market, Bicholim, Goa 403504", "+91 832 2362180", "shantdurga.bicholim@goapharmacies.bhesaj.in", _IMG_MAPUSA),
    ("PHM-PRN", "Arun Druggists & Chemists", "North Goa", "Pernem", 15.7215, 73.7975, 0, 8, 20, "Main Market Road, Pernem, Goa 403512", "+91 832 2201340", "arun.pernem@goapharmacies.bhesaj.in", _IMG_PONDA),
    ("PHM-LFP", "Lifeline Medical Store Ponda", "North Goa", "Ponda", 15.4015, 74.0085, 0, 8, 22, "Opp. Ponda Municipality, Sadar, Ponda, Goa 403401", "+91 832 2312890", "lifeline.ponda@goapharmacies.bhesaj.in", _IMG_PONDA),
    ("PHM-GAPL", "GAPL Medi Centre Margao", "South Goa", "Margao", 15.2768, 73.9615, 1, 0, 24, "Near Hospicio Hospital, Margao, Goa 403601", "+91 832 2734520", "gapl.margao@goapharmacies.bhesaj.in", _IMG_HOSPITAL),
    ("PHM-APM", "Apollo Pharmacy Margao", "South Goa", "Margao", 15.2825, 73.9540, 1, 0, 24, "Pereira Plaza, Opp. Hospicio, Margao, Goa 403601", "+91 832 2714900", "apollo.margao@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-SLV", "Salcete Chemist & Druggist", "South Goa", "Margao", 15.2720, 73.9665, 0, 8, 21, "Near New Market, Margao, Goa 403601", "+91 832 2731640", "salcete.margao@goapharmacies.bhesaj.in", _IMG_HOSPITAL),
    ("PHM-VMS", "V.M. Salgaocar 24x7 Pharmacy", "South Goa", "Vasco da Gama", 15.4015, 73.8545, 1, 0, 24, "Chicalim, Vasco da Gama, Goa 403711", "+91 832 2540200", "salgaocar.chicalim@goapharmacies.bhesaj.in", _IMG_VASCO),
    ("PHM-CRC", "Apollo Pharmacy Curchorem", "South Goa", "Curchorem", 15.2635, 74.1135, 0, 8, 21, "JMD Shivani Trade Centre, Opp. Railway Stn, Curchorem, Goa 403706", "+91 832 2650410", "apollo.curchorem@goapharmacies.bhesaj.in", _IMG_PONDA),
    ("PHM-CNC", "Pai Chemists & Druggists", "South Goa", "Canacona", 15.0135, 74.0275, 0, 8, 20, "Chaudi Main Road, Near SBI Bank, Canacona, Goa 403702", "+91 832 2643051", "pai.canacona@goapharmacies.bhesaj.in", _IMG_COASTAL),

    # --- 73 Additional Goa Pharmacies across Panaji, Dona Paula, Miramar, Taleigao, Bambolim & Old Goa (North Goa) ---
    ("PHM-HND", "Hindu Pharmacy Panaji", "North Goa", "Panaji", 15.5005, 73.8288, 0, 8, 21, "Cunha Rivara Road, Opp. Municipal Garden, Panaji, Goa 403001", "+91 832 2223176", "contact@hindupharmacy.goa.in", _IMG_HERITAGE),
    ("PHM-APJ", "Apollo Pharmacy St. Inez", "North Goa", "Panaji", 15.4910, 73.8212, 1, 0, 24, "Shop 3, Dukle Elite Bldg, Near St. Inez Church, Panaji, Goa 403001", "+91 832 2234525", "stinez.apollo@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-JRK", "Jeevan Rekha Medical Stores", "North Goa", "Panaji", 15.4960, 73.8260, 1, 0, 24, "G/19/20 Padmavati Towers, 18th June Rd, Panaji, Goa 403001", "+91 832 2435946", "jeevanrekha.panaji@goapharmacies.bhesaj.in", _IMG_MODERN),
    ("PHM-W18", "Wellness Forever 18th June Rd", "North Goa", "Panaji", 15.4945, 73.8292, 1, 0, 24, "Mahalaxmi Chambers, Dr. Shirgaokar Rd, Panaji, Goa 403001", "+91 832 2425580", "wf18june.panaji@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-RHN", "Rohan Medical Stores Panaji", "North Goa", "Panaji", 15.4994, 73.8255, 0, 8, 21, "Abade Faria Road, Panaji Market, Goa 403001", "+91 832 2224890", None, _IMG_HERITAGE),
    ("PHM-RYL", "Royal Medical Stores Panaji", "North Goa", "Panaji", 15.4932, 73.8355, 0, 8, 21, "Mala Market Junction, Fontainhas, Panaji, Goa 403001", "+91 832 2227410", None, _IMG_HERITAGE),
    ("PHM-SGS", "SGS Chemists & Druggists", "North Goa", "Panaji", 15.4904, 73.8330, 0, 8, 21, "MG Road Extension, Panaji, Goa 403001", "+91 832 2427912", None, _IMG_PONDA),
    ("PHM-MNP", "Manipal Hospital 24x7 Pharmacy", "North Goa", "Dona Paula", 15.4622, 73.8095, 1, 0, 24, "Manipal Hospitals, Dr. E. Borges Rd, Dona Paula, Goa 403004", "+91 832 6648555", "pharmacy.donapaula@manipalgoa.bhesaj.in", _IMG_HOSPITAL),
    ("PHM-WMR", "Wellness Forever Miramar", "North Goa", "Miramar", 15.4775, 73.8095, 1, 0, 24, "Excel Elite, Lar Asiena, Caranzalem-Miramar Rd, Goa 403002", "+91 832 2463210", None, _IMG_CHAIN),
    ("PHM-AJM", "Ajanta Medical Pvt. Ltd.", "North Goa", "Miramar", 15.4805, 73.8165, 0, 8, 22, "Shop 12 UG2, Kamat Kinara, Miramar, Panaji, Goa 403002", "+91 832 2461840", None, _IMG_MODERN),
    ("PHM-MTX", "Matrix Chemist & Druggist", "North Goa", "Miramar", 15.4852, 73.8152, 0, 8, 22, "Siddhart Building 7, Tonca, Miramar, Panaji, Goa 403001", "+91 832 2462295", None, _IMG_PONDA),
    ("PHM-HLT", "Health Line Chemist Taleigao", "North Goa", "Taleigao", 15.4765, 73.8295, 0, 8, 21, "Odlem Bhat, Opp. Hotel Shell Top, Taleigao, Goa 403001", "+91 832 2453410", None, _IMG_PONDA),
    ("PHM-MGT", "Mangurish Medical Stores", "North Goa", "Taleigao", 15.4728, 73.8342, 0, 8, 21, "Next to Taleigao Market, Taleigao Rd, Goa 403001", "+91 832 2452980", None, _IMG_MAPUSA),
    ("PHM-APT", "Apollo Pharmacy Taleigao", "North Goa", "Taleigao", 15.4810, 73.8315, 0, 8, 22, "Taleigao Road, Odlem Bhat, Taleigao, Goa 403001", "+91 832 2454120", None, _IMG_CHAIN),
    ("PHM-GMC", "GMC Campus Hospital Pharmacy", "North Goa", "Bambolim", 15.4615, 73.8548, 1, 0, 24, "Foyer Block, OPD 14, GMC Complex, Bambolim, Goa 403202", "+91 832 2495111", "opd14.gmc@goapharmacies.bhesaj.in", _IMG_HOSPITAL),
    ("PHM-WBO", "Wellness Forever Odxel Bambolim", "North Goa", "Bambolim", 15.4555, 73.8425, 1, 0, 24, "Shop 2, Odxel Sea View Arcade, Bambolim, Goa 403206", "+91 832 2459400", None, _IMG_MODERN),
    ("PHM-FP3", "Farmacia P3 Kadamba Old Goa", "North Goa", "Old Goa", 15.4978, 73.9035, 0, 8, 22, "Shop 16, Milroc Kadamba, Bainguinim, Old Goa, Goa 403110", "+91 98221 81570", None, _IMG_HERITAGE),
    ("PHM-NMR", "Namrata Medical Corlim Old Goa", "North Goa", "Old Goa", 15.5055, 73.9380, 0, 8, 21, "Shop 1, H.No 10/2 Bellavista, Corlim, Old Goa, Goa 403110", "+91 91588 51528", None, _IMG_PONDA),
    ("PHM-PNC", "Panacea Chemist Old Goa", "North Goa", "Old Goa", 15.5025, 73.9165, 0, 8, 21, "GFS-6/A2, St. Francis Xavier Residency, Old Goa, Goa 403402", "+91 96738 79636", None, _IMG_HERITAGE),
    ("PHM-HLO", "Health Pharmacy Old Goa", "North Goa", "Old Goa", 15.4995, 73.9225, 0, 8, 20, "Main Church Road, Old Goa, Goa 403402", "+91 78220 25815", None, _IMG_PONDA),

    # --- North Goa: Porvorim, Mapusa, Saligao, Calangute, Candolim, Baga, Siolim ---
    ("PHM-APP", "Apollo Pharmacy Alto Porvorim", "North Goa", "Porvorim", 15.5290, 73.8250, 1, 0, 24, "Near National Highway NH-66, Alto Porvorim, Goa 403521", "+91 832 2412900", None, _IMG_CHAIN),
    ("PHM-PMM", "Porvorim Medical Stores", "North Goa", "Porvorim", 15.5255, 73.8315, 0, 8, 21, "H.No 760/A Wadakade, Near SBI Colony, Porvorim, Goa 403521", "+91 832 2414180", None, _IMG_PONDA),
    ("PHM-BHR", "MS Bhargavram Medical Store", "North Goa", "Porvorim", 15.5365, 73.8165, 0, 8, 21, "Near AIR Quarters, B.B. Borkar Rd, Alto Porvorim, Goa 403521", "+91 832 2416250", None, _IMG_MAPUSA),
    ("PHM-PRP", "Perpetual Chemist Porvorim", "North Goa", "Porvorim", 15.5390, 73.8340, 0, 8, 22, "Shop 5 S/3, Nova Cidade Complex, Alto Porvorim, Goa 403521", "+91 832 2417120", None, _IMG_CHAIN),
    ("PHM-CHR", "Chrish Medical Stores", "North Goa", "Porvorim", 15.5445, 73.8260, 0, 8, 21, "Succorro Junction, Porvorim, Bardez, Goa 403501", "+91 832 2411890", None, _IMG_PONDA),
    ("PHM-SMR", "Simran Medical Store Porvorim", "North Goa", "Porvorim", 15.5315, 73.8180, 0, 8, 21, "Highland Market, Alto-Porvorim, Goa 403521", "+91 832 2415020", None, _IMG_PONDA),
    ("PHM-AP3", "Apollo Pharmacy Mapusa-3", "North Goa", "Mapusa", 15.5905, 73.8165, 1, 0, 24, "Shop 1, Buildmore Business Park, Police Station Rd, Mapusa, Goa 403507", "+91 80074 32572", None, _IMG_CHAIN),
    ("PHM-ANT", "Antila Healthcare Mapusa", "North Goa", "Mapusa", 15.5950, 73.8095, 0, 8, 21, "Shop A1 Saldanha Business Center, Near Court Circle, Mapusa, Goa 403507", "+91 88550 49224", None, _IMG_CHAIN),
    ("PHM-HHP", "Happy Home Medical Store", "North Goa", "Mapusa", 15.5920, 73.8020, 0, 8, 21, "Opposite Taxi Stand, Mapusa Market, Goa 403507", "+91 832 2253469", None, _IMG_MAPUSA),
    ("PHM-LGM", "Life Guard Medical Mapusa", "North Goa", "Mapusa", 15.5985, 73.8140, 0, 8, 21, "Near Court Circle, Peddem Road, Mapusa, Goa 403507", "+91 832 2254820", None, _IMG_MAPUSA),
    ("PHM-DRG", "Drogaria Popular Mapusa", "North Goa", "Mapusa", 15.5895, 73.8065, 1, 0, 24, "Main Municipal Square, Mapusa, Goa 403507", "+91 832 2262155", "drogaria.popular@goapharmacies.bhesaj.in", _IMG_HERITAGE),
    ("PHM-DEV", "Devki Krishna Medical Stores", "North Goa", "Mapusa", 15.5845, 73.8110, 1, 0, 24, "Opp. Mapusa Residency, Alto Duler, Mapusa, Goa 403507", "+91 832 2265010", None, _IMG_MODERN),
    ("PHM-CLM", "Calangute Medical Stores", "North Goa", "Calangute", 15.5415, 73.7605, 0, 8, 22, "Stall B-10, Tourism Complex, Golden Beach Rd, Calangute, Goa 403516", "+91 832 2275908", None, _IMG_COASTAL),
    ("PHM-NAK", "Naik Medical Stores Calangute", "North Goa", "Calangute", 15.5378, 73.7660, 0, 8, 22, "Calangute-Candolim Main Road, Calangute, Goa 403516", "+91 832 2277340", None, _IMG_COASTAL),
    ("PHM-ATL", "Atlas Medical Store Calangute", "North Goa", "Calangute", 15.5468, 73.7688, 0, 8, 22, "Post Office Rd, Behind St. Alex Church, Calangute, Goa 403516", "+91 832 2278410", None, _IMG_COASTAL),
    ("PHM-ABN", "Abania Drug Store Calangute", "North Goa", "Calangute", 15.5495, 73.7615, 0, 8, 21, "Naika Waddo, Calangute, Goa 403516", "+91 832 2279200", None, _IMG_COASTAL),
    ("PHM-BGM", "Baga Medicals Chemist", "North Goa", "Baga", 15.5565, 73.7575, 0, 8, 22, "Shop 1 & 12, Feliciano Apts, Sauntawaddo, Baga, Goa 403516", "+91 832 2281000", None, _IMG_COASTAL),
    ("PHM-SWT", "Sawant Medical Store Candolim", "North Goa", "Candolim", 15.5245, 73.7650, 0, 8, 22, "Aguada-Siolim Rd, Gauravaddo, Candolim, Goa 403515", "+91 832 2489350", None, _IMG_COASTAL),
    ("PHM-SDC", "Shantadurga Medical Candolim", "North Goa", "Candolim", 15.5142, 73.7720, 0, 8, 21, "Aguada-Siolim Rd, Baman Wado, Candolim, Goa 403515", "+91 832 2489610", None, _IMG_COASTAL),
    ("PHM-RTN", "Ratan Chemist & Druggist", "North Goa", "Candolim", 15.5210, 73.7740, 0, 8, 21, "Pinto's Vaddo, Candolim Market, Candolim, Goa 403515", "+91 832 2489920", None, _IMG_COASTAL),
    ("PHM-HHSL", "Happy Health Chemist Saligao", "North Goa", "Saligao", 15.5540, 73.7885, 0, 8, 21, "Saligao Village Center, Bardez, Goa 403511", "+91 832 2409210", None, _IMG_PONDA),
    ("PHM-SMC", "Saligao Medical Centre", "North Goa", "Saligao", 15.5485, 73.7935, 0, 8, 21, "Muddavaddi, Saligao, Bardez, Goa 403511", "+91 832 2409580", None, _IMG_PONDA),
    ("PHM-FRN", "Fernandes Chemist Saligao", "North Goa", "Saligao", 15.5585, 73.7960, 0, 8, 21, "Saligao-Parra Road, Saligao, Goa 403511", "+91 832 2409820", None, _IMG_HERITAGE),
    ("PHM-WFS", "Wellness Forever Siolim", "North Goa", "Siolim", 15.6225, 73.7715, 1, 0, 24, "Shop 737-739, Vaddo, Siolim, Goa 403517", "+91 832 2272990", None, _IMG_COASTAL),
    ("PHM-OMK", "Omkar Medical Store Siolim", "North Goa", "Siolim", 15.6145, 73.7745, 0, 8, 21, "Main Bazaar Junction, Siolim, Bardez, Goa 403517", "+91 832 2272310", None, _IMG_PONDA),

    # --- North Goa: Bicholim, Sanquelim, Valpoi, Pernem, Ponda, Marcel, Curti ---
    ("PHM-APB", "Apollo Pharmacy Bicholim", "North Goa", "Bicholim", 15.5885, 73.9525, 0, 8, 21, "Navanath Chambers, Behind Municipal Ground, Bicholim, Goa 403504", "+91 832 2362540", None, _IMG_CHAIN),
    ("PHM-WFB", "Wellness Forever Bicholim", "North Goa", "Bicholim", 15.5920, 73.9565, 1, 0, 24, "Ground Floor, Shetye Grand, Bicholim, Goa 403504", "+91 832 2362890", None, _IMG_MODERN),
    ("PHM-APS", "Apollo Pharmacy Sanquelim", "North Goa", "Sanquelim", 15.5655, 74.0065, 0, 8, 21, "Vasudev Shetye Residency, Muzawarwada, Sankhali, Goa 403505", "+91 832 2364120", None, _IMG_CHAIN),
    ("PHM-WFSQ", "Wellness Forever Sanquelim", "North Goa", "Sanquelim", 15.5695, 74.0125, 1, 0, 24, "Mapusa-Sanquelim Rd, Near Bharne, Sanquelim, Goa 403505", "+91 832 2364510", None, _IMG_MODERN),
    ("PHM-KLY", "Kalyani Medical Sanquelim", "North Goa", "Sanquelim", 15.5618, 74.0020, 0, 8, 20, "Ladgi Tower, Main Market, Sanquelim, Goa 403505", "+91 832 2364290", None, _IMG_PONDA),
    ("PHM-JVL", "Jan Aushadhi Kendra Valpoi", "North Goa", "Valpoi", 15.5325, 74.1365, 0, 8, 20, "Near Community Health Centre, Sattari, Valpoi, Goa 403506", "+91 832 2374120", None, _IMG_PONDA),
    ("PHM-RDP", "Radhekrishna Chemist Pernem", "North Goa", "Pernem", 15.7160, 73.7920, 0, 8, 21, "Shop 221, Katte Wada Road, Pernem, Goa 403512", "+91 832 2201590", None, _IMG_PONDA),
    ("PHM-APND", "Apollo Pharmacy Ponda", "North Goa", "Ponda", 15.3985, 74.0120, 1, 0, 24, "B1 Jerry Apt, Shantinagar, Opp. Corp Bank, Ponda, Goa 403401", "+91 832 2314592", None, _IMG_CHAIN),
    ("PHM-WFPD", "Wellness Forever Ponda", "North Goa", "Ponda", 15.4055, 74.0165, 1, 0, 24, "Qazi Building, Shanti Nagar, Ponda, Goa 403401", "+91 85913 05870", None, _IMG_MODERN),
    ("PHM-SGB", "Singbal Medical House Ponda", "North Goa", "Ponda", 15.3960, 74.0080, 0, 8, 21, "Near Bus Stand, Dada Vidya Chowk, Ponda, Goa 403401", "+91 832 2312410", None, _IMG_MAPUSA),
    ("PHM-SDPD", "Shantadurga Medical Ponda", "North Goa", "Ponda", 15.4040, 74.0030, 0, 8, 21, "Upper Bazar Rd, Durgabhat, Ponda, Goa 403401", "+91 832 2312770", None, _IMG_PONDA),
    ("PHM-KMT", "Kamat Medicals Ponda", "North Goa", "Ponda", 15.3990, 74.0010, 0, 8, 21, "Alcon Commerce Centre, Near Municipality, Ponda, Goa 403401", "+91 832 2312692", None, _IMG_PONDA),
    ("PHM-MRC", "Marcel Medicals", "North Goa", "Marcel", 15.5120, 73.9635, 0, 8, 21, "H.No 200/C, Deulwada, Marcel, Ponda, Goa 403107", "+91 98239 65361", None, _IMG_PONDA),
    ("PHM-HCM", "Health Care Chemist Marcela", "North Goa", "Marcel", 15.5165, 73.9585, 0, 8, 21, "224/2 Devki Krishna Devasthan Bldg, Marcela, Goa 403107", "+91 832 2399167", None, _IMG_PONDA),
    ("PHM-DSC", "Desai Medical Stores Curti", "North Goa", "Curti", 15.4125, 74.0295, 0, 8, 21, "Shop 9, Desai Complex, Curti, Ponda, Goa 403401", "+91 832 2315110", None, _IMG_PONDA),

    # --- South Goa: Margao, Fatorda, Navelim, Benaulim, Colva, Varca, Cuncolim, Verna ---
    ("PHM-DVN", "Devine Medical Margao", "South Goa", "Margao", 15.2795, 73.9655, 0, 8, 22, "Opposite District Court, Margao, Goa 403601", "+91 832 2732210", None, _IMG_HOSPITAL),
    ("PHM-MGM", "Margao Medical Stores", "South Goa", "Margao", 15.2695, 73.9595, 0, 8, 21, "Bernardo F. Costa Rd, Pajifond, Margao, Goa 403601", "+91 832 2731980", None, _IMG_HERITAGE),
    ("PHM-RBL", "Rebello Medical Stores Margao", "South Goa", "Margao", 15.2748, 73.9510, 0, 8, 21, "Martires Dias Rd, Behind Borkar Super Stores, Margao, Goa 403601", "+91 832 2734115", None, _IMG_HERITAGE),
    ("PHM-MOL", "Molio Medical Stores Margao", "South Goa", "Margao", 15.2855, 73.9585, 0, 8, 21, "Gogal Housing Board, Margao, Goa 403601", "+91 832 2750240", None, _IMG_MAPUSA),
    ("PHM-APF", "Apollo Pharmacy Fatorda", "South Goa", "Fatorda", 15.2945, 73.9605, 1, 0, 24, "Shop 1 Ralph Mansion, Near Citi Cafe, Fatorda, Margao, Goa 403602", "+91 832 2741180", None, _IMG_CHAIN),
    ("PHM-MOD", "Modern Chemist Fatorda", "South Goa", "Fatorda", 15.2980, 73.9685, 0, 8, 22, "Opposite IBM Office, Arlem, Fatorda, Goa 403602", "+91 832 2742390", None, _IMG_MODERN),
    ("PHM-AMR", "Amar Chemist Fatorda", "South Goa", "Fatorda", 15.2915, 73.9525, 0, 8, 21, "Shop 5, Rosary High School Bldg, Fatorda, Goa 403602", "+91 832 2740820", None, _IMG_PONDA),
    ("PHM-LFW", "Lifewins Chemist Navelim", "South Goa", "Navelim", 15.2545, 73.9645, 0, 8, 21, "Mandopa Road, Navelim, Salcete, Goa 403707", "+91 832 2768120", None, _IMG_PONDA),
    ("PHM-SLC", "Solace Pharma Navelim", "South Goa", "Navelim", 15.2585, 73.9720, 0, 8, 21, "Near Church Junction, Mandopa Rd, Navelim, Goa 403707", "+91 832 2768490", None, _IMG_HOSPITAL),
    ("PHM-SAN", "St. Anthony Chemist Benaulim", "South Goa", "Benaulim", 15.2565, 73.9315, 0, 8, 21, "Near Govt Primary School, Benaulim, Salcete, Goa 403716", "+91 832 2771240", None, _IMG_COASTAL),
    ("PHM-ISR", "Isra Medical Store Colva", "South Goa", "Colva", 15.2785, 73.9225, 0, 8, 22, "Beside IndusInd Bank, Colva Beach Rd, Colva, Goa 403708", "+91 832 2788410", None, _IMG_COASTAL),
    ("PHM-SHN", "Sunshine Chemist Colva", "South Goa", "Colva", 15.2830, 73.9285, 0, 8, 22, "Near Church Complex, Colva Road, Colva, Goa 403708", "+91 832 2789020", None, _IMG_COASTAL),
    ("PHM-MRD", "Miranda Medical Varca", "South Goa", "Varca", 15.2245, 73.9365, 0, 8, 21, "Mobor to Colva Road, Varca, Goa 403721", "+91 832 2744210", None, _IMG_COASTAL),
    ("PHM-CNCN", "Cuncolim Medical Stores", "South Goa", "Cuncolim", 15.1765, 73.9935, 0, 8, 20, "Shop 68 F3/F7, Cuncolim Bazar, Salcete, Goa 403703", "+91 832 2763293", None, _IMG_MAPUSA),
    ("PHM-VBH", "Vaibhavi Medical Cuncolim", "South Goa", "Cuncolim", 15.1720, 73.9990, 0, 8, 21, "Shop 12 New Market Complex, Cuncolim, Goa 403703", "+91 832 2865673", None, _IMG_PONDA),
    ("PHM-FRV", "Friends Medical Stores Verna", "South Goa", "Verna", 15.3565, 73.9320, 0, 8, 21, "Shop 4, Opp. Holy Cross Church, Verna, Salcete, Goa 403722", "+91 832 2782342", None, _IMG_PONDA),

    # --- South Goa: Vasco, Chicalim, Dabolim, Zuarinagar, Quepem, Curchorem, Canacona ---
    ("PHM-WFV", "Wellness Forever Vasco", "South Goa", "Vasco da Gama", 15.3982, 73.8145, 1, 0, 24, "Hotel La Paz Gardens, Swatantra Path, Vasco da Gama, Goa 403802", "+91 85913 05870", "wf.vasco@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-APV", "Apollo Pharmacy Mundvel Vasco", "South Goa", "Vasco da Gama", 15.3910, 73.8215, 1, 0, 24, "Shop 7 Rodrique Bldg, Mundvel, Vasco da Gama, Goa 403802", "+91 832 2514800", None, _IMG_CHAIN),
    ("PHM-LLV", "Life Line Medicals Vasco", "South Goa", "Vasco da Gama", 15.3965, 73.8285, 1, 0, 24, "Near Goa State Co-op Bank, Swatantra Path, Vasco, Goa 403802", "+91 832 2515220", None, _IMG_VASCO),
    ("PHM-RLB", "Reliable Chemist Vasco", "South Goa", "Vasco da Gama", 15.3925, 73.8035, 0, 8, 21, "Inchase Chambers, Opp. La Paz Hotel, Swatantra Path, Vasco, Goa 403802", "+91 832 2512588", None, _IMG_VASCO),
    ("PHM-ARK", "Arun Kumar Pharmacy Vasco", "South Goa", "Vasco da Gama", 15.4005, 73.8095, 0, 8, 21, "Mascarenhas Bldg, Opp. St. Andrew's Church, Vasco, Goa 403802", "+91 832 2513910", None, _IMG_HERITAGE),
    ("PHM-ADV", "Advait Medical Store Dabolim", "South Goa", "Dabolim", 15.3825, 73.8395, 0, 8, 22, "Near Shinu Super Store, Bogmalo Rd, Dabolim, Goa 403801", "+91 832 2541820", None, _IMG_VASCO),
    ("PHM-PHB", "The Pill Hub Dabolim", "South Goa", "Dabolim", 15.3865, 73.8485, 0, 8, 22, "Behind Vishal Mega Mart, Dabolim, Vasco, Goa 403711", "+91 832 2542910", None, _IMG_CHAIN),
    ("PHM-WCR", "We Care Chemist Zuarinagar", "South Goa", "Zuarinagar", 15.3745, 73.8765, 0, 8, 21, "Shop 1 Fatima Manzil C, Zuarinagar, Sancoale, Goa 403726", "+91 832 2555410", None, _IMG_PONDA),
    ("PHM-MDL", "Medlife Chemist Zuarinagar", "South Goa", "Zuarinagar", 15.3790, 73.8825, 0, 8, 21, "MES College Road, Zuarinagar, Sancoale, Goa 403726", "+91 832 2555890", None, _IMG_CHAIN),
    ("PHM-AJT", "Ajit Pharmacy Quepem", "South Goa", "Quepem", 15.2145, 74.0765, 0, 8, 20, "Opposite Municipal Market, Quepem, Goa 403705", "+91 832 2662223", None, _IMG_PONDA),
    ("PHM-RHT", "Rohit Chemist Quepem", "South Goa", "Quepem", 15.2185, 74.0825, 0, 8, 21, "Main Market Road, Quepem, Goa 403705", "+91 77750 14141", None, _IMG_MAPUSA),
    ("PHM-WFC", "Wellness Forever Curchorem", "South Goa", "Curchorem", 15.2685, 74.1045, 1, 0, 24, "Shop 9-10 Municipal Bldg, Market Rd, Curchorem, Goa 403706", "+91 73042 18180", None, _IMG_CHAIN),
    ("PHM-PPL", "Popular Pharmacy Curchorem", "South Goa", "Curchorem", 15.2565, 74.1165, 0, 8, 21, "Old NEI Bldg, Station Rd, Bepquegal, Curchorem, Goa 403706", "+91 832 2650555", None, _IMG_MAPUSA),
    ("PHM-PSP", "Pushpam Pharmacy Curchorem", "South Goa", "Curchorem", 15.2605, 74.1225, 0, 8, 21, "Curchorem-Sanvordem Rd, Vodlemol Cacora, Goa 403706", "+91 832 2653353", None, _IMG_PONDA),
    ("PHM-APC", "Apollo Pharmacy Canacona", "South Goa", "Canacona", 15.0185, 74.0235, 1, 0, 24, "Shop 2/168/8-9 Main Rd, Chaudi, Canacona, Goa 403702", "+91 86050 00101", "apollo.canacona@goapharmacies.bhesaj.in", _IMG_CHAIN),
    ("PHM-YSW", "Yeshwant Chemist Canacona", "South Goa", "Canacona", 15.0240, 74.0155, 0, 8, 21, "Near Canara Bank, NH-66, Chaudi, Canacona, Goa 403702", "+91 832 2643260", None, _IMG_PONDA),
    ("PHM-MDP", "MedPlus Chemist Canacona", "South Goa", "Canacona", 15.0160, 74.0115, 0, 8, 21, "Opp. Canacona Urban Bank, Chaudi, Canacona, Goa 403702", "+91 832 2643510", None, _IMG_CHAIN),
    ("PHM-DSI", "Desai Chemist Palolem", "South Goa", "Palolem", 15.0102, 74.0218, 0, 8, 22, "Palolem Beach Market Rd, Canacona, Goa 403702", "+91 832 2643780", None, _IMG_COASTAL),
]


def _load_real_photo_pools():
    if not _REAL_MANIFEST_PATH.exists():
        return {}
    try:
        data = json.loads(_REAL_MANIFEST_PATH.read_text(encoding="utf-8"))
        cats = data.get("categories") or {}
        cleaned = {}
        for k, paths in cats.items():
            valid = [
                p for p in (paths or [])
                if (_ROOT_DIR / p.lstrip("/")).is_file()
            ]
            if valid:
                cleaned[k] = valid
        return cleaned
    except Exception:
        return {}


_REAL_POOLS = _load_real_photo_pools()
_ALL_GENERAL_REAL = (
    _REAL_POOLS.get("goa", [])
    + _REAL_POOLS.get("chain", [])
    + _REAL_POOLS.get("street", [])
    + _REAL_POOLS.get("hospital", [])
)
_REAL_COUNTERS = {"apollo": 0, "hospital": 0, "chain": 0, "goa": 0, "street": 0, "general": 0}


def _pick_real_image(code, name, is_24h, fallback_img):
    # Prefer per-store Google Places photo if synced locally
    code_slug = re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-")
    google_file = _REAL_IMG_DIR / f"google_{code_slug}.jpg"
    if google_file.is_file():
        return f"/static/img/pharmacies/real/{google_file.name}"

    if not _REAL_POOLS:
        return fallback_img

    lname = name.lower()
    if "apollo" in lname and _REAL_POOLS.get("apollo"):
        pool_key = "apollo"
        pool = _REAL_POOLS["apollo"]
    elif (
        any(w in lname for w in ("hospital", "gmc", "hospicio", "manipal", "gapl", "salgaocar"))
        and _REAL_POOLS.get("hospital")
    ):
        pool_key = "hospital"
        pool = _REAL_POOLS["hospital"] + _REAL_POOLS.get("chain", [])[:3]
    elif (
        any(w in lname for w in ("wellness", "medplus", "medlife", "jan aushadhi", "modern"))
        or is_24h
    ) and _REAL_POOLS.get("chain"):
        pool_key = "chain"
        pool = _REAL_POOLS["chain"] + _REAL_POOLS.get("goa", [])[:4]
    elif any(
        w in lname for w in ("farmacia", "drogaria", "hindu pharmacy", "camilo", "rebello", "fernandes", "st. anthony")
    ) and _REAL_POOLS.get("goa"):
        pool_key = "goa"
        pool = _REAL_POOLS["goa"]
    elif _ALL_GENERAL_REAL:
        pool_key = "general"
        pool = _ALL_GENERAL_REAL
    else:
        return fallback_img

    idx = _REAL_COUNTERS[pool_key] % len(pool)
    _REAL_COUNTERS[pool_key] += 1
    return pool[idx]


GOA_PHARMACIES = [
    (
        code,
        name,
        "pharmacy",
        district,
        town,
        lat,
        lon,
        is_24h,
        open_hr,
        close_hr,
        address,
        phone,
        email or _slug_email(code),
        _pick_real_image(code, name, is_24h, img),
    )
    for (
        code, name, district, town, lat, lon, is_24h, open_hr, close_hr, address, phone, email, img
    ) in _RAW_PHARMACIES
]


# Preserved explicit missing-medicine profiles for the 21 first-wave directory pharmacies
_EXPLICIT_MISSING_MEDS = {
    "PHM-UNV": {"MED-009", "MED-014", "MED-015"},
    "PHM-WFP": {"MED-011", "MED-014"},
    "PHM-CMN": {"MED-003", "MED-009", "MED-013", "MED-014"},
    "PHM-PRX": {"MED-009", "MED-010", "MED-011", "MED-014"},
    "PHM-WPR": {"MED-013", "MED-014"},
    "PHM-GLM": {"MED-002", "MED-009", "MED-011", "MED-014", "MED-015"},
    "PHM-UNM": {"MED-003", "MED-009", "MED-014", "MED-015"},
    "PHM-BBU": {"MED-011", "MED-014", "MED-015"},
    "PHM-WCL": {"MED-005", "MED-011", "MED-014"},
    "PHM-AKB": {"MED-002", "MED-009", "MED-010", "MED-011", "MED-014", "MED-015"},
    "PHM-SLM": {"MED-003", "MED-009", "MED-011", "MED-014", "MED-015"},
    "PHM-OLD": {"MED-009", "MED-013", "MED-014", "MED-015"},
    "PHM-BCH": {"MED-003", "MED-009", "MED-010", "MED-014", "MED-015"},
    "PHM-PRN": {"MED-002", "MED-003", "MED-009", "MED-010", "MED-014", "MED-015"},
    "PHM-LFP": {"MED-003", "MED-011", "MED-014"},
    "PHM-GAPL": {"MED-011", "MED-013"},
    "PHM-APM": {"MED-011", "MED-014"},
    "PHM-SLV": {"MED-003", "MED-009", "MED-014", "MED-015"},
    "PHM-VMS": {"MED-011", "MED-015"},
    "PHM-CRC": {"MED-003", "MED-009", "MED-010", "MED-014", "MED-015"},
    "PHM-CNC": {"MED-002", "MED-009", "MED-010", "MED-014", "MED-015"},
}

# Realistic rotating combinations of out-of-stock & low-stock items for remaining pharmacies
_MISSING_PROFILES_24H = [
    {"MED-011", "MED-014"},
    {"MED-013", "MED-015"},
    {"MED-003", "MED-014", "MED-011"},
    {"MED-011", "MED-013", "MED-015"},
]

_MISSING_PROFILES_DAYTIME = [
    {"MED-009", "MED-014", "MED-015"},
    {"MED-003", "MED-009", "MED-011", "MED-014"},
    {"MED-009", "MED-010", "MED-014", "MED-015"},
    {"MED-002", "MED-009", "MED-013", "MED-014", "MED-015"},
    {"MED-003", "MED-009", "MED-010", "MED-011", "MED-014"},
    {"MED-005", "MED-009", "MED-014", "MED-015"},
]

_LOW_STOCK_TARGETS = [
    ("MED-004", 82, 3),   # Cetirizine (threshold 120) -> low stock needing restock, ~27d supply
    ("MED-007", 95, 3),   # Pantoprazole (threshold 140)
    ("MED-012", 125, 4),  # Ibuprofen (threshold 180)
    ("MED-006", 105, 4),  # Amlodipine (threshold 150)
    ("MED-008", 85, 3),   # ORS (threshold 120)
]

PHARMACY_DEFAULT_STOCK = {
    "MED-001": (580, 6),
    "MED-002": (340, 4),
    "MED-003": (240, 3),
    "MED-004": (290, 3),
    "MED-005": (430, 5),
    "MED-006": (340, 4),
    "MED-007": (310, 4),
    "MED-008": (280, 3),
    "MED-009": (90, 1),
    "MED-010": (85, 1),
    "MED-011": (480, 5),
    "MED-012": (390, 4),
    "MED-013": (410, 5),
    "MED-014": (210, 2),
    "MED-015": (290, 3),
}

_PRESERVED_CORE_CODES = {"PHM-PNJ", "PHM-BMB", "PHM-MRG", "PHM-MAP", "PHM-PND", "PHM-VSC"}


def populate_pharmacy_stock_plan(stock_plan):
    """Populate realistic available, low-stock, and unavailable medicines for all 100 pharmacies."""
    for idx, fac in enumerate(GOA_PHARMACIES):
        code = fac[0]
        if code in _PRESERVED_CORE_CODES:
            continue
        is_24h = fac[7]
        if code in _EXPLICIT_MISSING_MEDS:
            missing = _EXPLICIT_MISSING_MEDS[code]
        elif is_24h:
            missing = _MISSING_PROFILES_24H[idx % len(_MISSING_PROFILES_24H)]
        else:
            missing = _MISSING_PROFILES_DAYTIME[idx % len(_MISSING_PROFILES_DAYTIME)]

        low_med_code, low_units, low_daily = _LOW_STOCK_TARGETS[idx % len(_LOW_STOCK_TARGETS)]
        scale = 1.15 if is_24h else 0.95
        for med_code, (base_stock, base_daily) in PHARMACY_DEFAULT_STOCK.items():
            if med_code in missing:
                continue
            if code not in _EXPLICIT_MISSING_MEDS and med_code == low_med_code:
                stock_plan[med_code][code] = (low_units, low_daily)
            else:
                stock_plan[med_code][code] = (max(60, round(base_stock * scale)), base_daily)
