# 2020 project records: data-quality counts and sample documents

Built from `data/raw/2020/0000.parquet` by `build_project_records` (10,001 records, one per
product). Reproduce: `uv run python reports/catalogs/scripts/validate_documents.py`.

## How many records have each field

| Field | Records | Share |
| --- | ---: | ---: |
| category | 9,171 | 91.7% |
| price | 9,838 | 98.4% |
| age | 5,960 | 59.6% |
| about | 9,728 | 97.3% |
| specs | 8,369 | 83.7% |
| description | 8,765 | 87.6% |
| main photo | 9,989 | 99.9% |
| color (primary) | 9,760 | 97.6% |

## Top-level categories

| Category | Records |
| --- | ---: |
| Toys & Games | 6,661 |
| (uncategorized) | 830 |
| Home & Kitchen | 708 |
| Clothing, Shoes & Jewelry | 630 |
| Sports & Outdoors | 540 |
| Baby Products | 214 |
| Arts, Crafts & Sewing | 124 |
| Office Products | 77 |

## Document size by field choice

| Fields | nan/None | Empty | Mean chars | Median | p99 | Max | Distinct docs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| default (title, category, about) | 33 | 0 | 520 | 413 | 1,655 | 2,751 | 9,961 |
| title only | 2 | 0 | 67 | 58 | 192 | 200 | 9,930 |
| + color | 33 | 0 | 571 | 464 | 1,708 | 2,804 | 9,976 |
| + price, age, color | 33 | 0 | 619 | 512 | 1,740 | 2,864 | 9,986 |
| all fields | 38 | 0 | 1,405 | 1,265 | 3,651 | 15,255 | 9,994 |

## Sample documents (all fields)

### B0164GYRBG

```text
Bell Star Wars 3D R2 D2 Multisport Helmet
Category: Sports & Outdoors > Outdoor Recreation > Cycling > Kids' Bikes & Accessories > Kids' Helmets
Price: $16.99 (2020 listing)
Color: white, blue (judged by a model from the photo)
About: Fits head sizes: 48-52 cm | Have a blast with your favorite droid | Extra 3D fun with r2-d2 | Extended rear coverage provides extra Protection | CPSC 1203 bike and ASTM F1492 skate Certified
Description: Have a blast with your favorite Droid in the star Wars 3D r2-d2 multisport toddler helmet. Fits ages 3 - 5 years with a head size of 48 - 52 cm. Extra 3D fun with r2-d2 and extended rear coverage provides extra protection. Cpsc 1203 bike and ASTM F1492 skate certified.
Specs: Shipping Weight: 10.4 ounces (View shipping rates and policies) | Domestic Shipping: This item is available for shipping in the U.S. except for California and to select countries outside the U.S. | International Shipping: This item can be shipped to select countries outside of the U.S. Learn More | ASIN: B0164GYRBG | Item model number: 7068222 | #129 in Kids' Bike Helmets
```

### B07944PNH6

```text
Hornit Mini Lids Multi-Sport Helmet with Rear Light | CPSC Certified for Biking, Skateboarding, and Skating | Fully Adjustable for Comfort and Safety
Category: Sports & Outdoors > Outdoor Recreation > Cycling > Kids' Bikes & Accessories > Kids' Helmets
Price: $29.44 - $49.99 (2020 listing)
Color: green, orange (judged by a model from the photo)
About: Mini Hornit helmets are a bit, no a LOT, cooler than most kids' bike helmets! Painstakingly designed to look stylish & fun (or quiet understated in the case of Stealth!), they are fully adjustable, comfortable, lightweight and actually something children will want to wear. | Rear Red Safety Light: Rear safety light alerts distracted drivers or pedestrians to your child's presence. Red LED light features 3 light modes and operates for 20+ hours. | Safety Certifications: CPSC tested and also certified to Europe’s highest EN1078 Certification | Fully Adjustable: Adjustable spin dial on rear of helmet ensures a perfect and safe fit for years to come. Small Helmet fits (48 - 53cm / 19-21") while Medium fits (53 - 58cm / 21-23"). | Hornit helmets are perfect for BMX, Cycling, Bikes, Roller Skating, Inline Skating, Skateboarding, and more. Made from durable, weather-proof plastic, Mini Lids will protect your kids as they brave the rain, snow, and wind.
Specs: Shipping Information: View shipping rates and policies | ASIN: B0829RFDC7 | #189 in Kids' Bike Helmets
```

### B005M02UHY

```text
3B Scientific U100061 Ultrasonic Continuous Wave Generator
Category: Toys & Games > Learning & Education > Science Kits & Toys
Price: $5,332.00 (2020 listing)
Color: white, red (judged by a model from the photo)
Description: Other Documentation User Manual | Ultrasonic continuous wave generator for producing continuous, high powered ultrasonic waves in a wide frequency range of up to 20 megahertz. Includes a multi frequency probe with waterproof cast sound transmitting surface. The transmitter frequency can be adjusted in digital increments of 1 hertz and is indicated on a display. The acoustic power can also be adjusted by regulating the transmitter voltage of the ultrasonic converter and can be turned on and off separately. The transmitting mode is shown by an indicator lamp. The transmitter voltage is shown on an LCD display. The transmitter output supplies a sinusoidal signal with a maximum amplitude of 40 V. The transmitter frequency can also be output as a TTL signal from a monitor terminal. There is also a suitable voltage output for controlling the red and green laser diodes in the Debye-Sears experiment. This, too, can be turned on and off separately and has its own indicator light. The apparatus automatically detects any laser probe that is connected and adjusts the control voltage accordingly. Generator frequency: Less than or equal to 20 megahertz. Multi frequency probe: 1-13 megahertz. Frequency increment: 1 hertz. Output signal: Continuously adjustable sinusoid 
```

### B000MREJQ2

```text
GameCraft® Jr. Hockey Replacement Sticks (SET
Category: Sports & Outdoors > Sports & Fitness > Leisure Sports & Game Room > Outdoor Games & Activities
Price: $6.99 (2020 listing)
Color: red, black (judged by a model from the photo)
About: Designed for use by children from Kindergarten to fourth grade | Durable, plastic shafts and blades | Set includes 3 replacements sticks in Red
Description: Set of 3 - 36'' replacement sticks with cycolac shafts and poly blades for GameCraftFloor Hockey - Jr. Set (MSHOCKJRY). .
Specs: Shipping Weight: 4 pounds (View shipping rates and policies) | ASIN: B000MREJQ2 | Item model number: 1150995 | #13549 in Outdoor Games & Activities | #62048 in Games & Accessories
```

### B07QXX9B8G

```text
Faux Real Youth 3D Photo-Realistic Long Sleeve Mesh Tattoo T-Shirt
Price: $26.55 - $29.00 (2020 listing)
Color: gray, white (judged by a model from the photo)
```
