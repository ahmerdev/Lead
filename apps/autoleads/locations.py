"""Country -> cities list used by the Auto Lead Agent form.

The form shows a country dropdown; picking a country loads that country's cities (searchable, multi-select).
Any city that is not listed can still be typed in by hand, so this list never limits what an agent can search.
Add a country or city by editing the text below (cities are separated by commas, biggest / most useful first).
"""

_RAW = {
    'Pakistan': (
        'Karachi, Lahore, Islamabad, Rawalpindi, Faisalabad, Multan, Peshawar, Quetta, Hyderabad, Gujranwala, Sialkot, '
        'Sargodha, Bahawalpur, Sukkur, Larkana, Sheikhupura, Jhang, Gujrat, Mardan, Kasur, Rahim Yar Khan, Sahiwal, Okara, '
        'Wah Cantt, Dera Ghazi Khan, Mirpur Khas, Nawabshah, Mingora, Chiniot, Kamoke, Sadiqabad, Burewala, Jacobabad, '
        'Muzaffargarh, Abbottabad, Mandi Bahauddin, Khanewal, Hafizabad, Kohat, Jhelum, Attock, Chakwal, Bannu, Swabi, '
        'Dera Ismail Khan, Mansehra, Gilgit, Muzaffarabad, Mirpur, Turbat, Gwadar, Khuzdar'
    ),
    'Afghanistan': 'Kabul, Kandahar, Herat, Mazar-i-Sharif, Jalalabad, Kunduz, Ghazni, Balkh',
    'Argentina': 'Buenos Aires, Cordoba, Rosario, Mendoza, La Plata, San Miguel de Tucuman, Mar del Plata, Salta',
    'Australia': 'Sydney, Melbourne, Brisbane, Perth, Adelaide, Gold Coast, Canberra, Newcastle, Wollongong, Hobart, Darwin, Geelong',
    'Bahrain': 'Manama, Riffa, Muharraq, Hamad Town, Isa Town, Sitra',
    'Bangladesh': 'Dhaka, Chittagong, Khulna, Rajshahi, Sylhet, Rangpur, Barisal, Comilla, Gazipur, Narayanganj, Mymensingh',
    'Belgium': 'Brussels, Antwerp, Ghent, Charleroi, Liege, Bruges, Leuven',
    'Brazil': 'Sao Paulo, Rio de Janeiro, Brasilia, Salvador, Fortaleza, Belo Horizonte, Manaus, Curitiba, Recife, Porto Alegre',
    'Canada': 'Toronto, Montreal, Vancouver, Calgary, Edmonton, Ottawa, Mississauga, Winnipeg, Brampton, Hamilton, Surrey, Quebec City, Halifax',
    'Chile': 'Santiago, Valparaiso, Concepcion, La Serena, Antofagasta, Temuco',
    'China': 'Shanghai, Beijing, Shenzhen, Guangzhou, Chengdu, Hangzhou, Wuhan, Chongqing, Nanjing, Tianjin, Hong Kong',
    'Colombia': 'Bogota, Medellin, Cali, Barranquilla, Cartagena, Bucaramanga',
    'Denmark': 'Copenhagen, Aarhus, Odense, Aalborg, Esbjerg',
    'Egypt': 'Cairo, Alexandria, Giza, Shubra El-Kheima, Port Said, Suez, Luxor, Mansoura, Tanta, Aswan',
    'France': 'Paris, Marseille, Lyon, Toulouse, Nice, Nantes, Strasbourg, Montpellier, Bordeaux, Lille, Rennes',
    'Germany': 'Berlin, Hamburg, Munich, Cologne, Frankfurt, Stuttgart, Dusseldorf, Leipzig, Dortmund, Essen, Bremen, Dresden, Hanover, Nuremberg',
    'India': (
        'Mumbai, Delhi, Bengaluru, Hyderabad, Ahmedabad, Chennai, Kolkata, Pune, Jaipur, Surat, Lucknow, Kanpur, Nagpur, '
        'Indore, Bhopal, Visakhapatnam, Patna, Vadodara, Ludhiana, Agra, Nashik, Chandigarh, Kochi, Coimbatore, Gurugram, Noida'
    ),
    'Indonesia': 'Jakarta, Surabaya, Bandung, Medan, Semarang, Makassar, Palembang, Denpasar, Yogyakarta, Tangerang',
    'Iran': 'Tehran, Mashhad, Isfahan, Karaj, Shiraz, Tabriz, Qom, Ahvaz',
    'Iraq': 'Baghdad, Basra, Mosul, Erbil, Sulaymaniyah, Najaf, Karbala, Kirkuk',
    'Ireland': 'Dublin, Cork, Limerick, Galway, Waterford, Drogheda',
    'Italy': 'Rome, Milan, Naples, Turin, Palermo, Genoa, Bologna, Florence, Bari, Catania, Venice, Verona',
    'Japan': 'Tokyo, Yokohama, Osaka, Nagoya, Sapporo, Fukuoka, Kobe, Kyoto, Kawasaki, Saitama, Hiroshima',
    'Jordan': 'Amman, Zarqa, Irbid, Aqaba, Salt, Madaba',
    'Kenya': 'Nairobi, Mombasa, Kisumu, Nakuru, Eldoret, Thika',
    'Kuwait': 'Kuwait City, Hawalli, Salmiya, Farwaniya, Jahra, Ahmadi',
    'Malaysia': 'Kuala Lumpur, George Town, Johor Bahru, Ipoh, Shah Alam, Petaling Jaya, Kuching, Kota Kinabalu, Malacca, Putrajaya',
    'Mexico': 'Mexico City, Guadalajara, Monterrey, Puebla, Tijuana, Leon, Cancun, Merida, Queretaro, Juarez',
    'Morocco': 'Casablanca, Rabat, Marrakesh, Fes, Tangier, Agadir, Meknes, Oujda',
    'Nepal': 'Kathmandu, Pokhara, Lalitpur, Biratnagar, Bharatpur, Birgunj, Butwal',
    'Netherlands': 'Amsterdam, Rotterdam, The Hague, Utrecht, Eindhoven, Groningen, Tilburg, Almere',
    'New Zealand': 'Auckland, Wellington, Christchurch, Hamilton, Tauranga, Dunedin',
    'Nigeria': 'Lagos, Abuja, Kano, Ibadan, Port Harcourt, Benin City, Kaduna, Enugu',
    'Norway': 'Oslo, Bergen, Trondheim, Stavanger, Drammen, Tromso',
    'Oman': 'Muscat, Salalah, Sohar, Nizwa, Sur, Seeb',
    'Philippines': 'Manila, Quezon City, Davao, Cebu City, Makati, Taguig, Pasig, Cagayan de Oro, Baguio',
    'Poland': 'Warsaw, Krakow, Lodz, Wroclaw, Poznan, Gdansk, Szczecin, Lublin',
    'Portugal': 'Lisbon, Porto, Braga, Coimbra, Faro, Funchal, Aveiro',
    'Qatar': 'Doha, Al Rayyan, Al Wakrah, Al Khor, Umm Salal, Lusail',
    'Russia': 'Moscow, Saint Petersburg, Novosibirsk, Yekaterinburg, Kazan, Nizhny Novgorod, Samara, Rostov-on-Don',
    'Saudi Arabia': 'Riyadh, Jeddah, Mecca, Medina, Dammam, Khobar, Dhahran, Taif, Tabuk, Abha, Buraidah, Jubail',
    'Singapore': 'Singapore',
    'South Africa': 'Johannesburg, Cape Town, Durban, Pretoria, Port Elizabeth, Bloemfontein, East London, Sandton',
    'South Korea': 'Seoul, Busan, Incheon, Daegu, Daejeon, Gwangju, Suwon, Ulsan',
    'Spain': 'Madrid, Barcelona, Valencia, Seville, Zaragoza, Malaga, Murcia, Palma, Bilbao, Alicante',
    'Sri Lanka': 'Colombo, Kandy, Galle, Jaffna, Negombo, Kurunegala, Matara, Batticaloa',
    'Sweden': 'Stockholm, Gothenburg, Malmo, Uppsala, Vasteras, Orebro',
    'Switzerland': 'Zurich, Geneva, Basel, Bern, Lausanne, Lucerne, Winterthur',
    'Thailand': 'Bangkok, Chiang Mai, Phuket, Pattaya, Nonthaburi, Hat Yai, Khon Kaen, Udon Thani',
    'Turkey': 'Istanbul, Ankara, Izmir, Bursa, Antalya, Adana, Konya, Gaziantep, Kayseri',
    'United Arab Emirates': 'Dubai, Abu Dhabi, Sharjah, Ajman, Al Ain, Ras Al Khaimah, Fujairah, Umm Al Quwain',
    'United Kingdom': 'London, Birmingham, Manchester, Glasgow, Liverpool, Leeds, Sheffield, Edinburgh, Bristol, Cardiff, Leicester, Bradford, Nottingham, Belfast, Newcastle upon Tyne',
    'United States': (
        'New York, Los Angeles, Chicago, Houston, Phoenix, Philadelphia, San Antonio, San Diego, Dallas, San Jose, Austin, '
        'Jacksonville, Fort Worth, Columbus, Charlotte, San Francisco, Indianapolis, Seattle, Denver, Washington, Boston, '
        'Nashville, Detroit, Portland, Las Vegas, Miami, Atlanta, Orlando, Tampa, Minneapolis'
    ),
    'Vietnam': 'Ho Chi Minh City, Hanoi, Da Nang, Hai Phong, Can Tho, Nha Trang, Hue',
}


def _split(text):
    out, seen = [], set()
    for part in text.split(','):
        part = part.strip()
        if part and part.lower() not in seen:
            seen.add(part.lower())
            out.append(part)
    return out


def _build():
    # Pakistan first (the main market), then everything else A-Z.
    names = sorted(_RAW, key=lambda n: (n != 'Pakistan', n))
    return [{'name': n, 'cities': _split(_RAW[n])} for n in names]


LOCATIONS = _build()

# Most cities one agent may search (the runner already caps a run at 12 searches: cities x keywords).
MAX_CITIES = 12
