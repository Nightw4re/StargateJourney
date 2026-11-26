package net.povstalec.sgjourney.common.sgjourney;

/** Seeded address sampling shared by the Java mod and the generated Rust module. */
public final class AddressGenerationRules
{
	private static final long MULTIPLIER = 25214903917L;
	private static final long SEED_MASK = 281474976710655L;

	public static int[] generate(int prefix, int size, int limit, long seed)
	{
		return sample(prefix, size, limit, seed, true);
	}

	/** Transporter IDs draw each glyph independently and permit repeated symbols. */
	public static int[] sample(int prefix, int size, int limit, long seed, boolean unique)
	{
		long state = (seed ^ MULTIPLIER) & SEED_MASK;
		int bound = limit - 1;
		int[] address = new int[size];
		while(true)
		{
			for(int index = 0; index < size; index++)
			{
				if(index == 0 && prefix > 0 && prefix < limit)
					address[index] = prefix;
				else
				{
					if(limit <= 1)
						throw new IllegalArgumentException("bound must be greater than origin");

					// java.util.Random.nextInt(1, limit) consumes 32 bits, including for powers of two.
					state = (state * MULTIPLIER + 11L) & SEED_MASK;
					int bits = (int)(state >> 16);
					if((bound & (bound - 1)) == 0)
						address[index] = (bits & (bound - 1)) + 1;
					else
					{
						int value = bits >>> 1;
						int symbol = value % bound;
						while((long)value + (bound - 1) - symbol > 2147483647L)
						{
							state = (state * MULTIPLIER + 11L) & SEED_MASK;
							value = (int)(state >> 17);
							symbol = value % bound;
						}
						address[index] = symbol + 1;
					}
				}
			}
			if(!unique || allDistinct(address))
				return address;
		}
	}

	private static boolean allDistinct(int[] address)
	{
		for(int index = 1; index < address.length; index++)
		{
			for(int previous = 0; previous < index; previous++)
			{
				if(address[index] == address[previous])
					return false;
			}
		}
		return true;
	}
}
