"""Interactive input() demo script for Anmol Python Studio."""


def main() -> None:
    name = input("Enter your name: ")
    age = int(input("Enter your age: "))
    city = input("Enter your city: ")

    print(f"\nHello {name}!")
    print(f"You are {age} years old (next year: {age + 1}) and live in {city}.")


if __name__ == "__main__":
    main()
